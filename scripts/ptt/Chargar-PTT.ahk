#Requires AutoHotkey v2.0
#SingleInstance Force
#UseHook True
Persistent True

global ConfigPath := A_ScriptDir "\config.ini"
; Log e estado em runtime ficam fora do repositório (config.ini aponta para C:\Chargar\PTT\logs).
global LogDir := IniRead(ConfigPath, "Integration", "LogDir", A_ScriptDir "\logs")
global LogPath := LogDir "\chargar-ptt.log"
global IconOffPath := A_ScriptDir "\mic-off.ico"
global IconOnPath := A_ScriptDir "\mic-on.ico"

; Nome como o AutoHotkey o lista (SoundGetName). Mute via API nativa: sem processo externo por
; consulta, que deixava o cursor de "carregando" preso (um processo novo a cada 500 ms).
global TargetDevice := IniRead(ConfigPath, "Device", "TargetDevice", "Virtual Mic (Virtual Mic for AudioRelay)")
global PollIntervalMs := Integer(IniRead(ConfigPath, "PTT", "PollIntervalMs", "500"))
global MaxRetries := Integer(IniRead(ConfigPath, "PTT", "MaxRetries", "3"))
global RetryDelayMs := Integer(IniRead(ConfigPath, "PTT", "RetryDelayMs", "80"))

global ShowOverlay := Integer(IniRead(ConfigPath, "UI", "ShowOverlay", "1"))
global OverlayX := Integer(IniRead(ConfigPath, "UI", "OverlayX", "24"))
global OverlayY := Integer(IniRead(ConfigPath, "UI", "OverlayY", "24"))
global OverlayW := Integer(IniRead(ConfigPath, "UI", "OverlayWidth", "176"))
global OverlayH := Integer(IniRead(ConfigPath, "UI", "OverlayHeight", "34"))
global StateFile := IniRead(ConfigPath, "Integration", "StateFile", LogDir "\ptt-state.txt")

global IsF9Held := false
global IsBusy := false
global CurrentState := "OFF"
global DeviceMissingLogged := false

if !DirExist(LogDir)
    DirCreate(LogDir)

OnExit(HandleExit)
OnError(HandleRuntimeError)
OnMessage(0x0011, HandleSystemShutdown) ; WM_QUERYENDSESSION
OnMessage(0x0016, HandleSystemShutdown) ; WM_ENDSESSION

; Posição arrastada pelo dono: guardada fora do config.ini (que está no git).
global PosFile := LogDir "\indicador.ini"
OverlayX := Integer(IniRead(PosFile, "UI", "OverlayX", OverlayX))
OverlayY := Integer(IniRead(PosFile, "UI", "OverlayY", OverlayY))
; Monitor removido ou posição fora da área virtual: volta ao canto padrão.
if (OverlayX < SysGet(76) || OverlayY < SysGet(77)
    || OverlayX + 40 > SysGet(76) + SysGet(78) || OverlayY + 20 > SysGet(77) + SysGet(79)) {
    OverlayX := 24
    OverlayY := 24
}

; Indicador flutuante no visual da HUD do Chargar (vivo/assets/styles.css): fundo #000502, verde #00ff41,
; Consolas, borda de 1 px na cor do estado. Não ativa (não rouba foco), mas aceita clique para arrastar.
global CorFundo := "000502", CorVerde := "00FF41", CorOff := "FF4D4D", CorBordaOff := "7A1F1F"
global PillGui := Gui("+AlwaysOnTop -Caption +ToolWindow +E0x08000000", "Chargar PTT")
PillGui.MarginX := 0
PillGui.MarginY := 0
PillGui.BackColor := CorBordaOff
PillGui.SetFont("s9 Bold", "Consolas")
PillGui.SetFont("s12")
global PillDot := PillGui.AddText("x1 y1 w24 h" (OverlayH - 2) " Center +0x200 Background" CorFundo " c" CorOff, "●")
PillGui.SetFont("s9")
global PillBrand := PillGui.AddText("x25 y1 w66 h" (OverlayH - 2) " +0x200 Background" CorFundo " c" CorVerde, "CHARGAR ·")
global PillText := PillGui.AddText("x91 y1 w" (OverlayW - 92) " h" (OverlayH - 2) " +0x200 Background" CorFundo " c" CorOff, "MIC OFF")
PillGui.OnEvent("Close", (*) => ExitApp())
OnMessage(0x0201, PillArrastar)    ; WM_LBUTTONDOWN
OnMessage(0x0232, PillSoltou)      ; WM_EXITSIZEMOVE
OnMessage(0x0020, PillCursor)      ; WM_SETCURSOR

; Build tray menu
A_TrayMenu.Delete()
A_TrayMenu.Add("Status: CHARGAR MIC OFF", (*) => "")
A_TrayMenu.Disable("Status: CHARGAR MIC OFF")
A_TrayMenu.Add()
A_TrayMenu.Add("Mostrar/Ocultar indicador", ToggleOverlay)
A_TrayMenu.Add("Bloquear microfone agora", (*) => ForceMute("manual-tray"))
A_TrayMenu.Add("Abrir config.ini", (*) => Run('notepad.exe "' ConfigPath '"'))
A_TrayMenu.Add("Abrir log", (*) => Run('notepad.exe "' LogPath '"'))
A_TrayMenu.Add()
A_TrayMenu.Add("Sair (bloqueia microfone)", (*) => ExitApp())

if (ShowOverlay)
    MostrarPill()

LogMsg("INFO", "Iniciando Chargar-PTT.ahk | Device=" TargetDevice)
ForceMute("startup")
SetTimer(WatchdogTick, PollIntervalMs)

*F9:: {
    global IsF9Held, IsBusy
    if (IsF9Held)
        return
    IsF9Held := true
    if (IsBusy)
        return
    IsBusy := true
    try {
        SoundSetMute(0, , TargetDevice)
        ; If user released F9 while /Unmute was executing, fail-closed immediately
        if !GetKeyState("F9", "P") {
            IsF9Held := false
            ForceMuteInternal("quick-release")
            return
        }
        muted := GetRealMuteState()
        if (muted == 0) {
            SetIndicator("ON", "f9-down")
        } else {
            LogMsg("WARN", "Dispositivo permaneceu mutado apos /Unmute (GetMute=" muted ")")
            SetIndicator("OFF", "unmute-verify-failed")
        }
    } catch as err {
        LogMsg("ERROR", "Falha em F9 down: " err.Message)
        ForceMuteInternal("f9-down-exception")
    } finally {
        IsBusy := false
    }
}

*F9 up:: {
    global IsF9Held, IsBusy
    IsF9Held := false
    if (IsBusy) {
        ; Wait briefly for in-flight F9 down to finish, then force mute
        Sleep(30)
    }
    ForceMute("f9-up")
}

WatchdogTick() {
    global IsF9Held, IsBusy, CurrentState, DeviceMissingLogged
    if (IsBusy)
        return
    f9Physical := GetKeyState("F9", "P")
    if (!f9Physical) {
        if (IsF9Held || CurrentState = "ON") {
            IsF9Held := false
            ForceMute("watchdog-key-up")
            return
        }
        muted := GetRealMuteState()
        if (muted != 1) {
            ; Either externally unmuted or device disconnected: try muting once
            try SoundSetMute(1, , TargetDevice)
            mutedAfter := GetRealMuteState()
            if (mutedAfter == 1) {
                DeviceMissingLogged := false
                LogMsg("WARN", "Microfone estava desmutado externamente; bloqueado novamente (fail-closed).")
            } else if (!DeviceMissingLogged) {
                DeviceMissingLogged := true
                LogMsg("WARN", "Dispositivo virtual indisponivel ou nao confirmou mute (GetMute=" mutedAfter "). Mantendo OFF.")
            }
            SetIndicator("OFF", "watchdog-recheck")
        } else {
            DeviceMissingLogged := false
            if (CurrentState != "OFF")
                SetIndicator("OFF", "watchdog-sync")
        }
    } else {
        ; F9 is physically held: ensure indicator reflects real state
        muted := GetRealMuteState()
        if (muted == 0 && IsF9Held) {
            if (CurrentState != "ON")
                SetIndicator("ON", "watchdog-sync")
        } else if (muted == 1) {
            if (CurrentState != "OFF")
                SetIndicator("OFF", "watchdog-sync")
        }
    }
}

ForceMute(reason := "") {
    global IsBusy
    if (IsBusy)
        return false
    IsBusy := true
    try {
        return ForceMuteInternal(reason)
    } finally {
        IsBusy := false
    }
}

ForceMuteInternal(reason := "") {
    global TargetDevice, MaxRetries, RetryDelayMs
    ok := false
    Loop MaxRetries {
        try {
            SoundSetMute(1, , TargetDevice)
            if (GetRealMuteState() == 1) {
                ok := true
                break
            }
        } catch as err {
            LogMsg("ERROR", "Excecao ao executar /Mute (" reason ", tentativa " A_Index "): " err.Message)
        }
        if (A_Index < MaxRetries)
            Sleep(RetryDelayMs)
    }
    SetIndicator("OFF", reason)
    if (!ok)
        LogMsg("WARN", "Nao foi possivel confirmar GetMute=1 apos /Mute (" reason "). Estado visual mantido em OFF (fail-closed).")
    return ok
}

GetRealMuteState() {
    global TargetDevice
    ; Sem log aqui: dispositivo ausente lança a cada tick; o watchdog registra uma vez (DeviceMissingLogged).
    try {
        return SoundGetMute(, TargetDevice)
    } catch {
        return -1
    }
}

SetIndicator(state, reason := "") {
    global CurrentState, PillGui, PillDot, PillText, IconOffPath, IconOnPath, StateFile
    global CorVerde, CorOff, CorBordaOff
    prev := CurrentState
    CurrentState := state
    if (state = "ON") {
        PillGui.BackColor := CorVerde
        PillDot.SetFont("c" CorVerde)
        PillText.SetFont("c" CorVerde)
        PillText.Value := "MIC ON"
        A_IconTip := "Chargar PTT — CHARGAR MIC ON"
        if FileExist(IconOnPath)
            TraySetIcon(IconOnPath)
        UpdateTrayStatus("Status: CHARGAR MIC ON")
    } else {
        PillGui.BackColor := CorBordaOff
        PillDot.SetFont("c" CorOff)
        PillText.SetFont("c" CorOff)
        PillText.Value := "MIC OFF"
        A_IconTip := "Chargar PTT — CHARGAR MIC OFF"
        if FileExist(IconOffPath)
            TraySetIcon(IconOffPath)
        UpdateTrayStatus("Status: CHARGAR MIC OFF")
    }
    if (prev != state || reason = "startup") {
        LogMsg("STATE", "MIC=" state " (" reason ")")
        try {
            if FileExist(StateFile)
                FileDelete(StateFile)
            FileAppend(state "`n", StateFile, "UTF-8")
        }
    }
}

UpdateTrayStatus(newLabel) {
    static lastLabel := "Status: CHARGAR MIC OFF"
    if (newLabel = lastLabel)
        return
    try {
        A_TrayMenu.Rename(lastLabel, newLabel)
        lastLabel := newLabel
    }
}

ToggleOverlay(*) {
    global ShowOverlay, PillGui
    ShowOverlay := !ShowOverlay
    if (ShowOverlay)
        MostrarPill()
    else
        PillGui.Hide()
}

MostrarPill() {
    global PillGui, OverlayX, OverlayY, OverlayW, OverlayH
    PillGui.Show("x" OverlayX " y" OverlayY " w" OverlayW " h" OverlayH " NoActivate")
    ; Cantos arredondados como os painéis da HUD; tamanho real (já com a escala de DPI).
    WinGetPos(, , &w, &h, PillGui)
    WinSetRegion("0-0 w" w " h" h " r12-12", PillGui)
}

EhDaPill(hwnd) {
    global PillGui
    return hwnd = PillGui.Hwnd || DllCall("GetParent", "ptr", hwnd, "ptr") = PillGui.Hwnd
}

PillArrastar(wParam, lParam, msg, hwnd) {
    global PillGui
    if !EhDaPill(hwnd)
        return
    PostMessage(0x00A1, 2, , , PillGui)  ; WM_NCLBUTTONDOWN + HTCAPTION: o Windows arrasta a janela
    return 0
}

PillSoltou(wParam, lParam, msg, hwnd) {
    global PillGui, PosFile, OverlayX, OverlayY
    if (hwnd != PillGui.Hwnd)
        return
    WinGetPos(&x, &y, , , PillGui)
    OverlayX := x
    OverlayY := y
    try {
        IniWrite(x, PosFile, "UI", "OverlayX")
        IniWrite(y, PosFile, "UI", "OverlayY")
    } catch as err {
        LogMsg("WARN", "Nao salvou a posicao do indicador: " err.Message)
    }
}

PillCursor(wParam, lParam, msg, hwnd) {
    if !EhDaPill(wParam)
        return
    DllCall("SetCursor", "ptr", DllCall("LoadCursor", "ptr", 0, "ptr", 32646, "ptr"))  ; IDC_SIZEALL
    return true
}

HandleExit(exitReason, exitCode) {
    LogMsg("INFO", "Encerrando Chargar-PTT (" exitReason "). Bloqueando microfone.")
    ForceMuteInternal("exit-" exitReason)
}

HandleSystemShutdown(wParam, lParam, msg, hwnd) {
    LogMsg("INFO", "Evento de sistema (" msg "). Bloqueando microfone.")
    ForceMuteInternal("system-shutdown")
    return true
}

HandleRuntimeError(exception, mode) {
    LogMsg("ERROR", "Erro inesperado: " exception.Message " em " exception.File ":" exception.Line)
    ForceMuteInternal("unexpected-error")
    return 0
}

LogMsg(level, msg) {
    global LogPath
    ts := FormatTime(A_Now, "yyyy-MM-dd HH:mm:ss")
    try FileAppend(ts " [" level "] " msg "`n", LogPath, "UTF-8")
}


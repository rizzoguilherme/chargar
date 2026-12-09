// PALMAS v7: duas palmas OU GET /ligar ligam o PC desligado e digitam a senha do Windows.
// v7: tambem manda o volume da voz (UDP, ~16 pacotes/s) ao receptor do Jarvis, que move o nucleo da tela.
// INMP441 canal esquerdo, L/R no GND | SCK->7, WS->16, SD->5 | Rele IN->17 | LED RGB GPIO 48
// Placa: ESP32S3 Dev Module, USB Mode "Hardware CDC and JTAG" (default), "USB CDC On Boot: Enabled".
// Porta nativa no PC = teclado HID + Serial (cadastro da senha); alimentacao pelo carregador na porta COM.
// Segredos (Wi-Fi, token, senha do PC) NAO ficam aqui: segredos.h (fora do git) e NVS (comando "senha").
#include <ESP_I2S.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <WebServer.h>
#include <Preferences.h>
#include <USB.h>
#include <USBHIDKeyboard.h>
#include "segredos.h"  // WIFI_SSID, WIFI_SENHA, TOKEN_LIGAR, PC_IP_BYTES, SENHA_ESPERA_MS; opcional: IP_FIXO_BYTES, GATEWAY_BYTES

const IPAddress PC_IP(PC_IP_BYTES);

// Volume da voz -> receptor (UDP, sem token: so anima a tela; o receptor aceita so IP privado e valida o pacote).
#ifndef NIVEL_PORTA
#define NIVEL_PORTA 8792
#endif
#ifndef TELA_PORTA
#define TELA_PORTA 8790
#endif
#ifndef TOKEN_TELA
#define TOKEN_TELA TOKEN_LIGAR
#endif
// Faixa do log10(RMS) das amostras de 24 bits mapeada para 0..255. Calibre com o comando serial "nivel".
const float NIVEL_LOG_MIN = 4.6f, NIVEL_LOG_MAX = 5.9f;
const unsigned long NIVEL_PERIODO_MS = 60;

const int PIN_SCK = 7, PIN_WS = 16, PIN_SD = 5, PIN_RELE = 17, PIN_LED = 48;

const long LIMIAR = 2500000;
const int SUBIDA_MIN = 5;
const unsigned long DUR_MIN_MS = 40, DUR_MAX_MS = 120;
const int AGUDOS_MIN = 25;
const unsigned long DUPLA_MIN_MS = 120, DUPLA_MAX_MS = 900;
const unsigned long PULSO_MS = 400, PAUSA_MS = 60000;
// Depois de digitar, confere se o PC logou; se nao, tenta de novo (boot lento ou tecla perdida). Janela do Windows: 2 tentativas.
const unsigned long VERIFICA_MS = 20000;
const int SENHA_TENTATIVAS = 2;
const int N_HIST = 12;
long hist[N_HIST];
int iHist = 0;

I2SClass i2s;
WiFiUDP udpNivel;
long rmsBloco = 0;  // media do modulo do ultimo bloco (voz), preenchida por lerBloco
WebServer servidor(80);
Preferences prefs;
USBHIDKeyboard Keyboard;

// Modulo active-LOW em 5 V: HIGH forte (3,3 V) nao o solta e pino flutuando capta ruido (testado em 26/11/2026).
// Fecha = OUTPUT LOW. Solto = INPUT_PULLUP (nivel estavel, corrente minima na entrada do modulo).
void releLigar()    { pinMode(PIN_RELE, OUTPUT); digitalWrite(PIN_RELE, LOW); }
void releDesligar() { pinMode(PIN_RELE, INPUT_PULLUP); }
void led(int r, int g, int b) { neopixelWrite(PIN_LED, r, g, b); }

// Registro em RAM (sobrevive ao PC desligado se a placa tem outra alimentacao): impresso quando a serial conecta ou com "log".
struct Reg { unsigned long t; char s[48]; };
Reg reg[24];
int nReg = 0, portaResp = 0;
void anota(const char* s) { if (nReg < 24) { reg[nReg].t = millis(); strlcpy(reg[nReg].s, s, sizeof(reg[nReg].s)); nReg++; } }
void imprimeLog() {
  Serial.println("--- REGISTRO (s desde o boot) ---");
  for (int i = 0; i < nReg; i++) Serial.printf("%6lu s  %s\n", reg[i].t / 1000, reg[i].s);
  Serial.println("--- fim ---");
}

// 1 = ligado, 0 = desligado, -1 = incerto (sem Wi-Fi).
int estadoPC() {
  if (WiFi.status() != WL_CONNECTED) return -1;
  portaResp = 0;
  static const uint16_t portasTeste[] = {TELA_PORTA, 5040, 445, 135};
  for (int k = 0; k < 4; k++) {
    WiFiClient t;
    if (t.connect(PC_IP, portasTeste[k], 300)) { t.stop(); portaResp = portasTeste[k]; return 1; }
  }
  return 0;
}

long lerBloco(long &agudos) {
  static int32_t buf[256];
  size_t n = i2s.readBytes((char*)buf, sizeof(buf));
  int pares = n / 8;
  if (pares < 2) { agudos = 0; rmsBloco = 0; return 0; }
  static long v[128];
  long long soma = 0;
  for (int i = 0; i < pares; i++) { v[i] = buf[2 * i] >> 8; soma += v[i]; }
  long media = soma / pares;
  long pico = 0;
  long long sAbs = 0, sDif = 0;
  for (int i = 0; i < pares; i++) {
    v[i] -= media;
    long a = v[i] < 0 ? -v[i] : v[i];
    if (a > pico) pico = a;
    sAbs += a;
    if (i > 0) { long d = v[i] - v[i - 1]; sDif += d < 0 ? -d : d; }
  }
  agudos = sAbs > 0 ? (long)((sDif * 50) / sAbs) : 0;
  rmsBloco = (long)(sAbs / pares);
  return pico;
}

// Maior volume visto na janela de NIVEL_PERIODO_MS, em 0..255. UDP nao bloqueia: nao atrapalha a deteccao de palmas.
bool nivelDebug = false;
void enviaNivel(unsigned long agora) {
  static long maxJanela = 0;
  static unsigned long tEnvio = 0;
  static int ultimo = -1;
  if (rmsBloco > maxJanela) maxJanela = rmsBloco;
  if (agora - tEnvio < NIVEL_PERIODO_MS) return;
  tEnvio = agora;
  float x = log10f((float)maxJanela + 1.0f);
  int n = (int)((x - NIVEL_LOG_MIN) / (NIVEL_LOG_MAX - NIVEL_LOG_MIN) * 255.0f);
  if (n < 0) n = 0;
  if (n > 255) n = 255;
  if (nivelDebug) Serial.printf("nivel rms=%ld -> %d\n", maxJanela, n);
  maxJanela = 0;
  if (WiFi.status() != WL_CONNECTED || (n == 0 && ultimo == 0)) return;  // silencio repetido nao precisa de pacote
  ultimo = n;
  char b[12];
  int len = snprintf(b, sizeof(b), "n %d", n);
  udpNivel.beginPacket(PC_IP, NIVEL_PORTA);
  udpNivel.write((const uint8_t*)b, len);
  udpNivel.endPacket();
}

long maxHist() {
  long m = 1;
  for (int i = 0; i < N_HIST; i++) if (hist[i] > m) m = hist[i];
  return m;
}

unsigned long tLedOff = 0;   // apaga o LED de aviso (vermelho/azul) depois de 3 s
bool emEstalo = false;
unsigned long t0 = 0, tPrimeira = 0, tLivreApos = 0, tBoot = 0, tWifi = 0, tSenha = 0, tVerifica = 0;
int tentativaSenha = 0;
long picoMax = 0, agudosPico = 0, subida = 0;
int baixos = 0;

// Avisa o receptor da tela do Jarvis (PC ligado) que houve duas palmas.
void avisarTela() {
  WiFiClient t;
  if (!t.connect(PC_IP, TELA_PORTA, 800)) return;
  t.print("GET /palmas HTTP/1.1\r\nHost: pc\r\nAuthorization: Bearer ");
  t.print(TOKEN_TELA);
  t.print("\r\nConnection: close\r\n\r\n");
  t.flush();
  delay(20);
  t.stop();
}

// Unico caminho que mexe no relé. Palmas e /ligar passam comSenha=true (decisao do dono em 26/11/2026).
const char* ligarPCx(bool comSenha) {
  if (millis() < tLivreApos) return "pausa";
  int e = estadoPC();
  if (e < 0) { led(0, 0, 40); tLedOff = millis() + 3000; return "sem_wifi"; }
  if (e == 1) { avisarTela(); led(40, 0, 0); tLedOff = millis() + 3000; tLivreApos = millis() + 3000; return "ja_ligado"; }
  led(0, 40, 0);
  releLigar();
  delay(PULSO_MS);
  releDesligar();
  led(0, 0, 0);
  tLivreApos = millis() + PAUSA_MS;
  tSenha = comSenha ? millis() + SENHA_ESPERA_MS : 0;
  tentativaSenha = 0;
  tVerifica = 0;
  if (comSenha) prefs.putBool("pend", true);   // a USB do PC pode reiniciar a placa ao ligar: lembra que falta digitar
  return "ligando";
}

const char* ligarPC(bool comSenha) {
  const char* r = ligarPCx(comSenha);
  char b[48];
  snprintf(b, sizeof(b), "ligar=%s porta=%d wifi=%d", r, portaResp, (int)WiFi.status());
  anota(b);
  return r;
}

// A 8790 (receptor Jarvis na LAN) ou 8700 so abrem depois do logon: se responde, o PC ja entrou.
bool pcLogado() {
  static const uint16_t portasLogado[] = {TELA_PORTA, 8700};
  for (int k = 0; k < 2; k++) {
    WiFiClient t;
    if (t.connect(PC_IP, portasLogado[k], 800)) { t.stop(); return true; }
  }
  return false;
}

// So roda se o relé foi acionado por /ligar; a senha vem da NVS, nunca do codigo.
void digitarSenha() {
  prefs.putBool("pend", false);
  String s = prefs.getString("senha", "");
  if (s.length() == 0) { Serial.println("senha nao cadastrada"); anota("senha: nao cadastrada"); return; }
  if (pcLogado()) { Serial.println("PC ja logado: nao digita"); anota("senha: pc ja logado"); return; }
  Keyboard.press(KEY_LEFT_CTRL);
  delay(30);
  Keyboard.release(KEY_LEFT_CTRL);
  delay(200);
  Keyboard.write(' ');   // dispensa a cortina da tela de bloqueio, se houver
  delay(1500);
  // Se o campo de senha ja estava focado antes do espaco, limpa qualquer caractere residual.
  Keyboard.press(KEY_LEFT_CTRL);
  Keyboard.press('a');
  delay(50);
  Keyboard.releaseAll();
  Keyboard.write(KEY_BACKSPACE);
  delay(100);
  for (size_t i = 0; i < s.length(); i++) {
    Keyboard.write((uint8_t)s[i]);
    delay(15);
  }
  delay(200);
  Keyboard.write(KEY_RETURN);
  Serial.println("senha digitada"); anota("senha: digitada");
  tVerifica = millis() + VERIFICA_MS;
}

// So 8790/8700 abrem depois do logon: se ainda fechadas, a senha nao entrou (Windows ainda carregando ou tecla errada).
void verificarLogon() {
  tVerifica = 0;
  if (pcLogado()) { anota("senha: pc logou"); return; }
  if (++tentativaSenha < SENHA_TENTATIVAS) { anota("senha: nao logou, retentando"); digitarSenha(); }
  else anota("senha: nao logou");
}

bool tokenOk() {
  String h = servidor.header("Authorization");
  String esperado = String("Bearer ") + TOKEN_LIGAR;
  if (h.length() != esperado.length()) return false;
  uint8_t d = 0;
  for (size_t i = 0; i < h.length(); i++) d |= h[i] ^ esperado[i];
  return d == 0;
}

// Sem delay (travaria o microfone): 5 tokens errados bloqueiam todos os pedidos por 30 s.
unsigned long bloqueadoAte = 0;
int falhas = 0;

bool autorizado() {
  if (millis() < bloqueadoAte) { servidor.send(429, "application/json", "{\"erro\":\"bloqueado\"}"); return false; }
  if (tokenOk()) { falhas = 0; return true; }
  if (++falhas >= 5) { falhas = 0; bloqueadoAte = millis() + 30000; }
  servidor.send(401, "application/json", "{\"erro\":\"negado\"}");
  return false;
}

void rotaLigar() {
  if (!autorizado()) return;
  const char* r = ligarPC(true);
  Serial.print("/ligar -> "); Serial.println(r);
  servidor.send(200, "application/json", String("{\"resultado\":\"") + r + "\"}");
}

// GET /log com o mesmo token: registro em RAM (palmas, ligar, senha), para conferir sem cabo serial.
void rotaLog() {
  if (!autorizado()) return;
  String o;
  for (int i = 0; i < nReg; i++) o += String(reg[i].t / 1000) + " s  " + reg[i].s + '\n';
  servidor.send(200, "text/plain", o);
}

void rotaEstado() {
  if (!autorizado()) return;
  int e = estadoPC();
  servidor.send(200, "application/json",
                String("{\"pc\":\"") + (e == 1 ? "ligado" : e == 0 ? "desligado" : "incerto") + "\"}");
}

void lerSerial() {
  if (!Serial.available()) return;
  String l = Serial.readStringUntil('\n');
  l.trim();
  if (l.startsWith("senha ")) { prefs.putString("senha", l.substring(6)); Serial.println("senha gravada"); }
  else if (l == "senha?") Serial.println(prefs.getString("senha", "").length() ? "senha cadastrada" : "sem senha");
  else if (l == "log") imprimeLog();
  else if (l == "nivel") { nivelDebug = !nivelDebug; Serial.println(nivelDebug ? "nivel: mostrando rms" : "nivel: oculto"); }
  else if (l == "rt") { releLigar(); delay(PULSO_MS); releDesligar(); Serial.println("pulso de teste"); }   // so por serial (acesso fisico), nao checa o PC
  else if (l == "senha-apagar") { prefs.remove("senha"); Serial.println("senha apagada"); }
}

void registrarPalma(unsigned long t) {
  if (tPrimeira == 0) {
    tPrimeira = t;
    Serial.println("  palma 1"); anota("palma 1");
  } else {
    unsigned long dt = t - tPrimeira;
    if (dt >= DUPLA_MIN_MS && dt <= DUPLA_MAX_MS) {
      Serial.print("  palma 2 dt="); Serial.println(dt);
      tPrimeira = 0;
      Serial.print("DUAS PALMAS -> "); Serial.println(ligarPC(true));
    } else {
      tPrimeira = t;
      Serial.println("  palma 1 (reinicia)");
    }
  }
}

void setup() {
  Serial.begin(115200);
  Serial.setTxTimeoutMs(0);   // sem terminal aberto, print nao pode travar o microfone nem atrasar o rele
  releDesligar();
  led(0, 0, 0);
  prefs.begin("chargar", false);
  Keyboard.begin(KeyboardLayout_pt_BR);
  USB.begin();
  for (int i = 0; i < N_HIST; i++) hist[i] = 0;
  WiFi.mode(WIFI_STA);
  WiFi.setTxPower(WIFI_POWER_8_5dBm);   // menos pico de corrente (evita brownout)
  WiFi.persistent(false);
#ifdef IP_FIXO_BYTES   // use se o DHCP do roteador nao entregar IP; escolha um IP livre fora do pool
  WiFi.config(IPAddress(IP_FIXO_BYTES), IPAddress(GATEWAY_BYTES), IPAddress(255, 255, 255, 0), IPAddress(GATEWAY_BYTES));
#endif
  WiFi.setScanMethod(WIFI_ALL_CHANNEL_SCAN);
  WiFi.setSortMethod(WIFI_CONNECT_AP_BY_SIGNAL);
  WiFi.setMinSecurity(WIFI_AUTH_WPA_PSK);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_SENHA);
  Serial.print("Conectando ao Wi-Fi");
  unsigned long tCon = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - tCon < 12000) { delay(500); Serial.print("."); }
  Serial.println();
  Serial.print("Status Wi-Fi: "); Serial.println(WiFi.status());   // 3=conectado 6=desconectado 5=conexao perdida
  if (WiFi.status() == WL_CONNECTED) { Serial.print("IP do ESP32: "); Serial.println(WiFi.localIP()); }
  static const char* cabecalhos[] = {"Authorization"};
  servidor.collectHeaders(cabecalhos, 1);
  servidor.on("/ligar", HTTP_GET, rotaLigar);
  servidor.on("/estado", HTTP_GET, rotaEstado);
  servidor.on("/log", HTTP_GET, rotaLog);
  servidor.begin();
  i2s.setPins(PIN_SCK, PIN_WS, -1, PIN_SD);
  if (!i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO)) {
    Serial.println("Falha ao iniciar I2S");
    while (true) delay(1000);
  }
  tBoot = millis();
  if (prefs.getBool("pend", false)) { tSenha = millis() + SENHA_ESPERA_MS; anota("boot com senha pendente"); }
  Serial.println("PALMAS v7 pronto");
}

void loop() {
  long ag;
  long p = lerBloco(ag);
  unsigned long agora = millis();
  enviaNivel(agora);

  servidor.handleClient();
  if (tLedOff != 0 && agora >= tLedOff) { tLedOff = 0; led(0, 0, 0); }
  static bool serialAntes = false;
  bool conectado = Serial;
  if (conectado && !serialAntes) imprimeLog();
  serialAntes = conectado;
  lerSerial();
  if (tSenha != 0 && agora >= tSenha) { tSenha = 0; digitarSenha(); }
  if (tVerifica != 0 && agora >= tVerifica) verificarLogon();

  if (WiFi.status() != WL_CONNECTED && agora - tWifi > 15000) {
    tWifi = agora;
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_SENHA);
  }

  if (agora < tBoot + 1000 || agora < tLivreApos) {
    for (int i = 0; i < N_HIST; i++) hist[i] = p;
    emEstalo = false;
    return;
  }

  if (!emEstalo) {
    if (p > LIMIAR) {
      emEstalo = true;
      t0 = agora;
      picoMax = p;
      agudosPico = ag;
      subida = p / maxHist();
      baixos = 0;
    } else {
      hist[iHist] = p;
      iHist = (iHist + 1) % N_HIST;
    }
  } else {
    if (p > picoMax) { picoMax = p; agudosPico = ag; }
    if (p < picoMax / 4) baixos++; else baixos = 0;
    bool fim = baixos >= 2;
    bool longo = (agora - t0) > 600;
    if (fim || longo) {
      unsigned long dur = agora - t0;
      Serial.print("som: pico="); Serial.print(picoMax);
      Serial.print(" subida="); Serial.print(subida);
      Serial.print("x dur="); Serial.print(dur);
      Serial.print("ms agudos="); Serial.print(agudosPico);
      if (longo) {
        Serial.println(" -> rejeitado (longo)");
      } else if (subida < SUBIDA_MIN) {
        Serial.println(" -> rejeitado (subida)");
      } else if (dur < DUR_MIN_MS || dur > DUR_MAX_MS) {
        Serial.println(" -> rejeitado (duracao)");
      } else if (agudosPico < AGUDOS_MIN) {
        Serial.println(" -> rejeitado (grave)");
      } else {
        Serial.println(" -> PALMA");
        registrarPalma(t0);
      }
      emEstalo = false;
      for (int i = 0; i < N_HIST; i++) hist[i] = p;
    }
  }

  if (tPrimeira != 0 && agora - tPrimeira > DUPLA_MAX_MS) tPrimeira = 0;
}

# PreToolUse: valida Bash sem executar nada do comando recebido.
$ErrorActionPreference = 'Stop'
try {
    $inputJson = [Console]::In.ReadToEnd()
    if ($inputJson.Length -gt 65536) { throw 'Entrada grande.' }
    $request = $inputJson | ConvertFrom-Json
    $permitidos = @("maestri say 'Sessao pronta.'", "maestri check 'Sessao Chargar'")
    if ($request.tool_name -is [string] -and $request.tool_name -ceq 'Bash' -and
        $request.tool_input.command -is [string] -and
        $permitidos -ccontains $request.tool_input.command) {
        exit 0
    }
} catch {
    # Entrada ausente/invalida tambem bloqueia; nao imprimir o comando ou o JSON.
}
[Console]::Error.WriteLine('Bash bloqueado: use somente as duas formas literais autorizadas.')
exit 2

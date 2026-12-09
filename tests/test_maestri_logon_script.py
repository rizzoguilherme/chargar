"""Requisitos estáticos da tarefa de logon, sem executar agendamento."""

from pathlib import Path


def test_registrar_tarefa_maestri_limitada_sem_executar():
    """Confere logon limitado e abertura sob demanda sem iniciar a tarefa."""
    script = Path(__file__).resolve().parents[1] / "scripts/registrar-tarefa-maestri.ps1"
    source = script.read_text(encoding="utf-8")
    assert "-RunLevel Limited" in source
    assert "-LogonType Interactive" in source
    assert "New-ScheduledTaskTrigger -AtLogOn -User $maestriUser" in source
    assert "$trigger.Delay = 'PT45S'" in source
    assert "$maestriExe = 'C:\\Program Files\\Maestri\\Maestri.exe'" in source
    assert "New-ScheduledTaskAction -Execute $maestriExe" in source
    assert "-TaskName 'Central IA - Maestri'" in source
    assert "-MultipleInstances IgnoreNew" in source
    # O padrão permite schtasks /run; só registrar, sem iniciar pelo instalador.
    assert "-DisallowDemandStart" not in source
    assert "Start-ScheduledTask" not in source

"""CT-NF-18 : chaque objectif de service du D11 a son alerte, et chaque alerte parvient à ses destinataires.

Les règles (ops/prometheus/alertes.yml) sont jouées par `promtool test rules` sur des séries qui franchissent chaque
seuil ; l'acheminement (ops/alertmanager/alertmanager.yml) est vérifié par `amtool config routes test`. Les deux
outils tournent dans leurs images officielles : le test est sauté si Docker n'est pas disponible.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

OPS = Path(__file__).resolve().parents[3] / "ops"
PROMETHEUS = "prom/prometheus:v3.1.0"
ALERTMANAGER = "prom/alertmanager:v0.28.0"

# Objectifs de service du D11, tous protégés par au moins une alerte.
OBJECTIVES = {
    "disponibilite_consultation",
    "disponibilite_copilot",
    "latence_recherche",
    "latence_copilot",
    "fraicheur",
    "file_validation",
    "integrite_journal",
    "sauvegardes",
    "latence_fiche",
}
RECEIVERS = {"astreinte", "securite", "reglementaire", "ia", "equipe", "direction"}


def docker_ok() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0


def tool(image: str, entrypoint: str, *args: str, workdir: str = "/ops") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "run", "--rm", "-v", f"{OPS}:/ops:ro", "-w", workdir, "--entrypoint", entrypoint, image, *args],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "MSYS_NO_PATHCONV": "1"},
    )


def rules() -> list[dict[str, object]]:
    data = yaml.safe_load((OPS / "prometheus" / "alertes.yml").read_text(encoding="utf-8"))
    return [r for g in data["groups"] for r in g["rules"]]


def test_every_objective_has_an_alert_with_known_recipients() -> None:
    covered = {str(r["labels"]["objectif"]) for r in rules()}  # type: ignore[index]
    assert covered == OBJECTIVES
    for r in rules():
        labels = r["labels"]
        assert isinstance(labels, dict) and labels["priorite"] in {"P1", "P2", "P3"}
        assert set(str(labels["destinataires"]).split(",")) <= RECEIVERS, r["alert"]
        assert r["annotations"]["summary"]  # type: ignore[index]
    tested = (OPS / "prometheus" / "alertes.test.yml").read_text(encoding="utf-8")
    for r in rules():  # chaque alerte est déclenchée par au moins un test
        assert f"alertname: {r['alert']}\n" in tested, r["alert"]


requires_docker = pytest.mark.skipif(not docker_ok(), reason="Docker indisponible : promtool et amtool non lancés")


@requires_docker
def test_each_threshold_crossing_fires_its_alert() -> None:
    checked = tool(PROMETHEUS, "promtool", "check", "config", "--syntax-only", "prometheus/prometheus.yml")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    run = tool(PROMETHEUS, "promtool", "test", "rules", "alertes.test.yml", workdir="/ops/prometheus")
    assert run.returncode == 0, run.stdout + run.stderr


@requires_docker
def test_each_alert_reaches_its_recipients() -> None:
    config = "--config.file=/ops/alertmanager/alertmanager.yml"
    assert tool(ALERTMANAGER, "amtool", "check-config", "/ops/alertmanager/alertmanager.yml").returncode == 0
    for r in rules():
        labels = r["labels"]
        assert isinstance(labels, dict)
        expected = sorted(str(labels["destinataires"]).split(","))
        run = tool(
            ALERTMANAGER,
            "amtool",
            "config",
            "routes",
            "test",
            config,
            f"alertname={r['alert']}",
            f'destinataires="{labels["destinataires"]}"',
            f"priorite={labels['priorite']}",
        )
        assert run.returncode == 0, run.stderr
        assert sorted(run.stdout.strip().split(",")) == expected, (r["alert"], run.stdout)

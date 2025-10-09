# AI-konsola (aicons)
**Open Source** · Terminal, który działa jak czat i „żyje” w Linuksie.  
Czyta logi, rozumie kontekst i proponuje bezpieczne kroki: **preview → confirm → run → rollback**.  
Lokalny LLM on‑prem, least‑privilege, pełny audyt oraz **Tryb Eksperta**, który uczy się Twoich komend.

[![Build](https://img.shields.io/github/actions/workflow/status/amnezja3/aicons/ci.yml?branch=main)](https://github.com/amnezja3/aicons/actions)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](#license)
[![Open Source](https://img.shields.io/badge/status-Open%20Source-brightgreen)](#ogłoszenie-open-source)

> Podmień `amnezja3/aicons` na właściwą nazwę repozytorium.

---

## Ogłoszenie Open Source
Projekt **AI‑konsola** został oficjalnie otwarty jako **open source** (licencja **Apache‑2.0**).  
Zapraszamy do współtworzenia: zgłaszajcie **issue**, dyskutujcie propozycje i wysyłajcie **PR‑y**.  
W Readme znajdziecie informacje o zasadach wkładu (DCO/CoC), security i roadmapie.

---

## Spis treści
- [Co to jest i po co?](#co-to-jest-i-po-co)
- [Funkcje w skrócie](#funkcje-w-skrócie)
- [Szybki start](#szybki-start)
  - [DEV (pipx, z Gita)](#dev-pipx-z-gita)
  - [STABLE (APT)](#stable-apt)
  - [Pierwsze uruchomienie](#pierwsze-uruchomienie)
  - [Demo zdarzeń (opcjonalne)](#demo-zdarzeń-opcjonalne)
- [Jak to działa (wysoki poziom)](#jak-to-działa-wysoki-poziom)
- [Model zdarzeń i reguł](#model-zdarzeń-i-reguł)
- [Planowanie i wykonanie](#planowanie-i-wykonanie)
- [Tryb Eksperta (skills)](#tryb-eksperta-skills)
- [Bezpieczeństwo i prywatność](#bezpieczeństwo-i-prywatność)
- [Konfiguracja](#konfiguracja)
- [Pakiety, systemd, sudoers](#pakiety-systemd-sudoers)
- [Telemetria i health-checki](#telemetria-i-health-checki)
- [Roadmapa](#roadmapa)
- [Contributing (wkład)](#contributing-wkład)
- [Zasady projektu (CoC, DCO, security)](#zasady-projektu-coc-dco-security)
- [FAQ / Troubleshooting](#faq--troubleshooting)
- [License](#license)

---

## Co to jest i po co?
**AI‑konsola** to terminal, który **zachowuje się jak czat z asystentem systemowym**. Na bieżąco czyta dzienniki (`journald`), statusy usług (`systemd`) i metryki, łączy je w zdarzenia i proponuje **klarowne plany kroków**. Każdy plan jest **transparentny** (diff/log) i **bezpieczny** (potwierdzenie + rollback).  
**Tryb Eksperta** zapisuje udane akcje jako **skills** (szablony komend), dzięki czemu kolejne interwencje to często jedno zdanie → Enter.

**Korzyści:** krótszy MTTR, mniej błędów operacyjnych, naturalna nauka CLI, niższy próg wejścia do Linuksa.

---

## Funkcje w skrócie
- **Czat w terminalu** z panelem zdarzeń na żywo.  
- **Event Bus → Reguły YAML → Plan kroków** (deterministycznie; LLM opcjonalnie).  
- **Preview → Confirm → Run → Rollback** (backupy `*.bak.TIMESTAMP`, audyt).  
- **Tryb Eksperta**: nl → template → params → tags, auto‑uzupełnianie.  
- **Least‑privilege**: whitelist `sudoers`, brak ogólnego shella jako root.  
- **Lokalny LLM** (Ollama) lub zdalny endpoint z **redakcją danych**.  
- **Pakiety .deb** (repo APT), unity `systemd`, `logrotate`.

---

## Szybki start

### DEV (pipx, z Gita)
> Dla szybkich iteracji na laptopie / VM.

```bash
sudo apt-get update && sudo apt-get install -y python3-pip pipx
pipx ensurepath
pipx install "git+https://github.com/amnezja3/aicons.git#egg=aicons"   # TODO: podmień amnezja3/aicons
aicons --help
```

**Jednorazowy setup systemu (Linux):**
```bash
sudo aicons --setup-system   # utworzy grupę 'aicons', sudoers, unity systemd, logrotate
```

### STABLE (APT)
> Dla serwerów/produkcyjnych hostów.

```bash
curl -fsSL https://repo.twojadomena/apt/public.gpg | sudo tee /etc/apt/keyrings/aicons.gpg >/dev/null
echo "deb [signed-by=/etc/apt/keyrings/aicons.gpg] https://repo.twojadomena/apt stable main" |   sudo tee /etc/apt/sources.list.d/aicons.list
sudo apt-get update
sudo apt-get install -y aicons
```
*(repo APT i .deb są w roadmapie; gotowe pliki znajdziesz w `defaults/` i `debian/`)*

### Pierwsze uruchomienie
W dwóch konsolach:
```bash
# 1) Event Bus (append JSONL – stub)
aicons busd

# 2) TUI — podgląd zdarzeń
aicons tui
```

### Demo zdarzeń (opcjonalne)
Jeśli dodałeś komendę `demo`, możesz wstrzyknąć event:
```bash
aicons demo svc.flap nginx
aicons demo disk.full 92 /
```

---

## Jak to działa (wysoki poziom)
```
┌────────────┐     zdarzenia      ┌──────────────┐   reguły+LLM   ┌───────────┐    kroki     ┌─────────────┐
│  Watcher   │ ───────────────▶   │  Event Bus   │ ─────────────▶ │  Rules/   │ ───────────▶ │  Planner /  │
│ (journald, │                    │ (UNIX+JSONL) │                │  LLM      │              │ Guard/Exec  │
│  systemd,  │ ◀───────────────   └──────────────┘ ◀────────────── └───────────┘ ◀──────────  └─────────────┘
│  inotify..)│     korelacja          ▲   ▲             TUI (chat)     ▼      preview/confirm/run/rollback
└────────────┘                         │   └────────────────────────────┘
                                       │        użytkownik (ENTER)
                               audit/backup/diff/log
```

---

## Model zdarzeń i reguł
**Event (skrót):**
```json
{
  "ts": "2025-10-09T12:34:56Z",
  "name": "svc.flap",
  "src": "dbus",
  "sev": "warn",
  "facts": { "service": "nginx", "restarts_1m": 3 }
}
```

**Reguła (YAML):**
```yaml
- id: R_SVC_FLAP
  match: { name: "svc.flap", where: "facts.restarts_1m >= 3" }
  actions:
    summary: "Usługa {{facts.service}} restartuje się wielokrotnie."
    plan:
      - { title:"Status",   tool:"svc.systemd", args:{service:"{{facts.service}}",action:"status"},  risk:"low" }
      - { title:"Logi",     tool:"sh",          args:{cmd:"journalctl -u {{facts.service}} -n 200 --no-pager"}, risk:"low" }
      - { title:"Nginx -t", tool:"sh",          args:{cmd:"sudo nginx -t"}, requires_root:true, risk:"low", when:"facts.service=='nginx'" }
      - { title:"Restart",  tool:"svc.systemd", args:{service:"{{facts.service}}",action:"restart"}, requires_root:true, risk:"medium" }
```

---

## Planowanie i wykonanie
**Plan (JSON, skrót):**
```json
{
  "intent": "service_nginx_recover",
  "summary": "Nginx flapping: diagnoza i restart po teście",
  "steps": [
    { "title":"Status", "tool":"svc.systemd", "args":{"service":"nginx","action":"status"}, "risk":"low" },
    { "title":"Test konfiguracji", "tool":"sh", "args":{"cmd":["nginx","-t"]}, "requires_root":true, "risk":"low" },
    { "title":"Restart", "tool":"svc.systemd", "args":{"service":"nginx","action":"restart"}, "requires_root":true, "risk":"medium" }
  ]
}
```
> Zanim cokolwiek ruszy, zobaczysz **Preview** (komendy/diffy/ryzyko). Dla zmian w plikach – **backup** i **Rollback**.

---

## Tryb Eksperta (skills)
Utrwalamy skuteczne polecenia: **opis → szablon → parametry → tagi**.

```yaml
- nl: "otwórz port 443"
  template: "sudo ufw allow {port}/tcp"
  params:
    port: { type: int, min: 1, max: 65535, default: 443 }
  tags: [security, ufw]
```

---

## Bezpieczeństwo i prywatność
- **Least‑privilege:** `/etc/sudoers.d/aicons` → tylko `systemctl`, `apt-get`, `ufw`, `journalctl`, `smartctl` itd.  
- **Confirm wg ryzyka:** auto‑confirm tylko dla `low` i narzędzi z allowlisty (bez roota).  
- **Diff + backup:** `fs.edit` zawsze pokazuje diff i robi kopię `.bak.TIMESTAMP`.  
- **Prywatność domyślnie lokalna:** LLM on‑prem (Ollama). Jeśli zdalny — **redakcja** (maskowanie tokenów/PII).

---

## Konfiguracja
Pliki domyślne (przykłady w [`defaults/`](defaults/)) trafiają do `/etc/aicons`:
```
/etc/aicons/
  policies.yaml     # polityki: view_only, risk.max_allowed, allowlist PATH, LLM on/off
  rules.yaml        # reguły deterministyczne (DSL YAML)
  prompts/plan_v1.txt
```

**Przykład `policies.yaml`:**
```yaml
mode: { view_only: false }
risk: { max_allowed: medium, confirm_required_for: [medium, high] }
exec:
  allow_shell_as_root: false
  path_whitelist: ["/usr/bin","/usr/sbin","/bin","/sbin"]
fs_edit:
  allow_paths: ["/etc","/usr/local/etc"]
  deny_paths: ["/etc/shadow","/etc/passwd"]
llm: { enabled: true, remote: false, redaction_level: strict }
```

---

## Pakiety, systemd, sudoers
- **Pakiet .deb**: pliki w `debian/` (build `dpkg-buildpackage`, patrz `scripts/make-deb.sh`).  
- **Unity systemd**: `aicons-bus.service`, `aicons-observer.service`, `aicons-tui@.service` (w `defaults/systemd/`).  
- **Logrotate**: `/etc/logrotate.d/aicons`.  
- **Sudoers**: `/etc/sudoers.d/aicons` (whitelist binarek).  

Po instalacji:
```bash
systemctl status aicons-bus aicons-observer
aicons health
```

---

## Telemetria i health-checki
- **CLI**: `aicons health`, `aicons rules_lint`.  
- **Exporter** (opcjonalnie): `/healthz`, `/metrics` (Prometheus).  
- **Metryki** (przykłady): `aicons_events_ingested_total`, `aicons_plans_emitted_total`, `aicons_plan_latency_ms`.

---

## Roadmapa
- **MVP (1–2 tyg.)**: Event Bus + Watcher (journald, `disk.full`), TUI, adaptery `pkg.apt`, `svc.systemd`, `fs.edit`, `sh`, sudoers, audyt.  
- **v1.0 (3–5 tyg.)**: DSL reguł (YAML), D‑Bus `systemd`, `inotify`, Tryb Eksperta (skills), integracje `ufw`, `nmcli`, `docker`, E2E.  
- **v1.5 (6–8 tyg.)**: korelacja zdarzeń, wyjaśnienia LLM (opcjonalnie), `smartctl`, `logrotate`, `fail2ban`, pakiety .deb/.rpm, metryki jakości.

Szczegóły w dokumentacji „Roadmap, wdrożenie i operacje”.

---

## Contributing (wkład)
Chcesz pomóc? Super!

1. **Zgłoś issue** lub dołącz do dyskusji.  
2. **Fork → branch → PR.** Krótki opis, testy, link do issue.  
3. **Style/CI:** `black`, `ruff`/`flake8`, `mypy` (jeśli włączony).  
4. **Bezpieczeństwo:** bez `shell=True`; tylko argv; maskuj sekrety.  
5. **DCO (Signed-off-by):** w commitach dodaj linijkę:
   ```
   Signed-off-by: Imię Nazwisko <email@domena>
   ```

Zobacz też `CONTRIBUTING.md` i `CODE_OF_CONDUCT.md` (dołączymy wkrótce).

---

## Zasady projektu (CoC, DCO, security)
- **Kodeks postępowania (CoC):** GitHub → `CODE_OF_CONDUCT.md` (przyjazna współpraca).  
- **DCO / CLA:** używamy **DCO** (Developer Certificate of Origin) – patrz sekcja wyżej.  
- **Zgłaszanie podatności:** wyślij prywatnie na `security@twojadomena` lub przez GitHub Security Advisories. Otrzymasz potwierdzenie i plan naprawy.  
- **Znaki towarowe:** „AI‑konsola / aicons” – użycie zgodnie z licencją; bez sugestii oficjalnego wsparcia bez zgody maintainerów.

---

## FAQ / Troubleshooting
**„`aicons` not recognized” w PowerShell**  
Użyj `python -m ai_console tui` albo dodaj `...\PythonXX\Scripts` do `PATH`.

**Błąd `Multiple top-level packages discovered` przy `pip install -e .`**  
W `pyproject.toml` ustaw jawnie pakiety:
```toml
[tool.setuptools.packages.find]
include = ["ai_console*"]
exclude = ["defaults*", "debian*", "tests*", "scripts*", ".*"]
```

**Mam dwa katalogi `planner/tools` i importy się gryzą**  
Usuń toplevel `planner/` (zostaje tylko `ai_console/planner/tools`).

**`python -m ai_console` mówi „Missing command”**  
To normalne — podaj subkomendę: `tui | observer | busd | rules_lint | health | demo`.

---

## License
Projekt jest dostępny na licencji **Apache‑2.0**. Zobacz plik [LICENSE](LICENSE).

> **Dlaczego to przybliża do Linuksa?**  
> AI‑konsola działa jak **mentor CLI**: z opisu problemu generuje jawne komendy, pokazuje **diff** przed zmianą i pozwala zatwierdzić jednym Enterem. Użytkownik widzi **co i dlaczego** zostało wykonane — realnie uczy się Linuksa w trakcie pracy.

```bash
ai-console/
├── pyproject.toml
├── README.md
├── LICENSE
├── VERSION
├── .gitignore
├── .editorconfig
├── .github/
│   └── workflows/ci.yml                 # lint+tests+build .deb
├── defaults/                            # to, co trafi do /etc/aicons w .deb
│   ├── policies.yaml
│   ├── rules.yaml
│   ├── prompts/plan_v1.txt
│   ├── logrotate/aicons
│   ├── sudoers/aicons
│   └── systemd/
│       ├── aicons-bus.service
│       ├── aicons-observer.service
│       └── aicons-tui@.service
├── debian/                              # pakietowanie .deb (opcjonalnie na start)
│   ├── control
│   ├── rules
│   ├── aicons.install
│   ├── aicons.postinst
│   ├── aicons.postrm
│   └── dirs
├── scripts/
│   ├── dev-setup.sh                     # pipx + --setup-system
│   └── make-deb.sh
├── tests/
│   ├── unit/
│   ├── e2e/
│   ├── fixtures/
│   │   ├── events/*.json
│   │   └── rules/*.yaml
│   └── golden/*.diff
└── ai_console/
    ├── __init__.py
    ├── __main__.py                      # CLI (Typer): tui, observer, busd, health, rules lint
    ├── paths.py                         # ścieżki (etc/home/var) i rozwiązywanie lokalizacji
    ├── config.py                        # ładowanie defaults + /etc/aicons + ENV
    ├── logging.py                       # jeden setup loggera + maskowanie sekretów
    ├── events.py                        # model Event + walidacja
    ├── bus.py                           # UNIX socket + JSONL append
    ├── observer/                        # "oczy i uszy"
    │   ├── __init__.py
    │   ├── observer.py                  # spina watchery → bus.event_sink
    │   ├── journald.py
    │   ├── dbus_systemd.py
    │   ├── metrics.py                   # disk.full itd.
    │   └── inotify_watch.py
    ├── rules/                           # DSL i silnik reguł
    │   ├── __init__.py
    │   ├── dsl.py
    │   ├── engine.py
    │   ├── linter.py
    │   └── schemas/rule.schema.json
    ├── skills/                          # Tryb Eksperta
    │   ├── __init__.py
    │   ├── store.py                     # YAML/SQLite
    │   └── matcher.py                   # fuzzy + ranking/tagi
    ├── planner/                         # od planu do wykonania
    │   ├── __init__.py
    │   ├── plan.py                      # struktury Plan/Step
    │   ├── guard.py                     # walidacje, risk, policies
    │   ├── exec.py                      # executor (simulate/confirm/run/rollback)
    │   └── tools/                       # adaptery narzędzi
    │       ├── __init__.py
    │       ├── registry.py              # rejestr/entry points
    │       ├── base.py
    │       ├── pkg_apt.py
    │       ├── svc_systemd.py
    │       ├── fs_edit.py
    │       └── sh.py
    ├── ui/
    │   ├── __init__.py
    │   └── tui.py                       # czat, panel zdarzeń, preview/confirm/run
    ├── llm/
    │   ├── __init__.py
    │   ├── adapter.py                   # interface LLM
    │   └── local_ollama.py              # implementacja (HTTP /api/chat)
    ├── telemetry/
    │   ├── __init__.py
    │   ├── metrics.py                   # liczniki + latencje
    │   └── exporter.py                  # /healthz, /metrics (opcjonalnie)
    └── utils/
        ├── __init__.py
        ├── redaction.py                 # maskowanie sekretów (regexy)
        ├── diff.py                      # unified diff dla fs.edit
        ├── shell.py                     # bezpieczne uruchamianie (argv)
        └── time.py
```

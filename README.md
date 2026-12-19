# Sinum dla Home Assistant

[![Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg)](https://www.hacs.xyz/docs/marketplace/)
[![Tests](https://github.com/eZero-pl/Sinum/actions/workflows/tests.yml/badge.svg)](https://github.com/eZero-pl/Sinum/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Lokalna integracja systemu **Sinum** firmy **TECH Sterowniki** z Home Assistant. Działa bez chmury: łączy się bezpośrednio z centralą przez jej oficjalne lokalne API.

Integrację rozwija i utrzymuje **[eZero](https://ezero.pl)**, autoryzowany instalator systemu Sinum.

> **Status: wersja testowa (0.1).** Integracja nie jest produktem TECH Sterowniki ani nie jest przez nich wspierana.

*English version below.*

## Co obsługuje

Integracja obejmuje **wszystkie typy urządzeń** opisane w dokumentacji API Sinum (v1.25.1): 213 rodzajów urządzeń na 11 magistralach (WTP, SBUS, TECH, Modbus, wirtualne, moduły własne Lua, LoRa, SMesh, alarmy, wideo, moduły systemowe).

| Urządzenia Sinum | W Home Assistant |
|---|---|
| Termostaty wirtualne, regulatory temperatury, klimatyzatory | `climate`: temperatura zadana, tryb grzanie/chłodzenie/wyłączone, harmonogram/ręczny |
| Przekaźniki, integratory przekaźników | `switch`, a `light` jeśli przeznaczenie = oświetlenie |
| Ściemniacze, sterowniki RGB, integratory RGB | `light`: jasność, kolor, barwa bieli, czas przejścia |
| Sterowniki rolet, integratory rolet, bramy | `cover`: pozycja, lamele, brama |
| Furtka (elektrozaczep) | `lock` |
| Wirtualny system alarmowy Sinum | `alarm_control_panel`: uzbrajanie i rozbrajanie PIN-em |
| Przyciski ścienne | `event`: kliknięcia i przytrzymania |
| Kamery | `camera` (snapshot) |
| Sceny | `button` |
| Czujniki, liczniki energii, falowniki, pompy ciepła, magazyny energii, ładowarki EV, Energy Center... | `sensor` / `binary_sensor` z poprawnymi jednostkami i klasami (gotowe do panelu Energia) |
| Ustawienia urządzeń (histereza, tryby, podświetlenie...) | `number` / `select` / `switch` (encje konfiguracyjne, domyślnie wyłączone) |

### Jak to działa

Katalog urządzeń (`catalog.json`) jest **generowany automatycznie z oficjalnej specyfikacji OpenAPI** ([apidocs.sinum.tech](https://apidocs.sinum.tech)). Dla każdego pola specyfikacja podaje typ, zakres, jednostkę i skalę, np. temperatura „×10” czy energia w Wh. Na tej podstawie integracja sama tworzy encje i przelicza wartości. Gdy TECH wyda nową wersję API, wystarczy ponownie wygenerować katalog:

```bash
python scripts/generate_catalog.py sinum-local.yaml
```

Zmiany stanu przychodzą na żywo przez WebSocket centrali (`/api/v1/ws`, zdarzenia `device_state_changed`), tak samo jak w panelu webowym Sinum. Gdy WebSocket działa, odpytywanie co 2 minuty służy tylko jako zabezpieczenie. Bez WebSocketu stan jest odpytywany co 15 s (do zmiany w opcjach).

## Instalacja

### Marketplace (Home Assistant 2026.11 i nowsze, zalecana)
1. **Ustawienia → Marketplace** (przy pierwszym wejściu zaakceptuj informację o dodatkach społeczności).
2. **Dodaj z linku** → `https://github.com/eZero-pl/Sinum`.
3. Zainstaluj **Sinum (TECH Sterowniki)**.

### HACS (Home Assistant 2026.10 i starsze)
HACS → menu ⋮ → **Własne repozytoria** → dodaj `https://github.com/eZero-pl/Sinum`, typ **Integracja**, zainstaluj i uruchom ponownie Home Assistant.

### Ręcznie
Skopiuj katalog `custom_components/sinum` do `config/custom_components/` i uruchom ponownie HA.

## Konfiguracja

1. W panelu webowym centrali Sinum utwórz **token API** (Ustawienia → Tokeny API). Wystarczy token krótki.
2. W HA: **Ustawienia → Urządzenia i usługi → Dodaj integrację → Sinum**.
3. Podaj adres IP centrali i token.

Urządzenia trafiają do pomieszczeń zgodnie z pokojami z Sinum, a moduły fizyczne (np. PS-08m) widać jako urządzenia nadrzędne.

### Opcje
- **Interwał odpytywania**: 5–300 s, domyślnie 15 s.
- **WebSocket**: natychmiastowe aktualizacje, domyślnie włączony.
- **Encje konfiguracyjne**: ustawienia urządzeń jako `number`/`select`/`switch`. Są tworzone wyłączone, więc włączasz tylko te, których potrzebujesz.
- **Import alarmu Satel**: domyślnie wyłączony. Centralę Satel podłącz do HA bezpośrednio wbudowaną integracją [Satel Integra](https://www.home-assistant.io/integrations/satel_integra/). Bez pośrednika jest szybciej i pewniej. Wirtualny alarm Sinum jest importowany zawsze.

### Usługi dla zaawansowanych
- `sinum.send_command`: dowolna komenda z API, np. `partial_open` dla bramy. Wartość podajesz w surowych jednostkach API.
- `sinum.set_property`: zmiana dowolnej zapisywalnej właściwości. Wartość podajesz w rzeczywistych jednostkach.

## Znane ograniczenia (wersja 0.1)

- Pompy ciepła, CWU, kotły, wentylacja i klimakonwektory mają na razie postać czujników i ustawień. Dedykowane encje `climate`/`water_heater` są w planach.
- Protokół WebSocket nie jest opisany w dokumentacji API. Integracja obsługuje format używany przez panel webowy (firmware 1.25). Gdy WebSocket jest niedostępny, dwa identyczne kliknięcia przycisku pod rząd mogą zlać się w jedno zdarzenie.
- Przy regionie „us” temperatury są w °F, ale pozostałe jednostki imperialne nie są jeszcze przeliczane.
- Nowe urządzenia i sceny są wykrywane automatycznie (integracja się przeładowuje).

## Jak powstał ten projekt

Integracja została napisana z pomocą AI (Claude, Anthropic): od analizy oficjalnej specyfikacji API, przez generator katalogu urządzeń, po kod i testy. Zakres, decyzje projektowe i testy na rzeczywistych instalacjach Sinum (centrala Sinum, moduły WTP, termostaty, czujniki) prowadzi autoryzowany instalator systemu Sinum z firmy eZero. Każda wersja przechodzi automatyczne testy (ponad 200 typów urządzeń z dokumentacji API oraz dane z prawdziwej centrali), zanim trafi do wydania.

## Zgłaszanie problemów

Dołącz **diagnostykę**: Ustawienia → Urządzenia i usługi → Sinum → ⋮ → Pobierz diagnostykę. Tokeny, adresy i identyfikatory są w niej zamazane, a zawiera wszystko, czego potrzeba, żeby obsłużyć nowe urządzenie.

---

# Sinum for Home Assistant (English)

Local integration for the **Sinum** smart-home system by **TECH Sterowniki** (TECH Controllers). It talks directly to the central unit's official local REST API, with no cloud. Maintained by [eZero](https://ezero.pl), an authorized Sinum installer. Not affiliated with TECH Sterowniki.

- Covers **every device type** in the Sinum API v1.25.1 (213 device kinds on 11 buses), with entities generated from the official OpenAPI spec.
- Platforms: climate, light, switch, cover, lock, alarm control panel, event, camera, button (scenes), sensor, binary sensor, number, select.
- Correct units and scaling (temperatures ×10, energy in Wh, ...); energy sensors are ready for the Energy dashboard.
- Live updates over the central unit's WebSocket (`device_state_changed` events), with polling as a fallback; config flow, options, reauth, reconfigure, diagnostics.

**Install:** on Home Assistant 2026.11+ go to Settings → Marketplace → *Add from link* and enter `https://github.com/eZero-pl/Sinum` (on older versions add it to HACS as a custom repository). Then add **Sinum** under Devices & services and enter the central unit's IP and an API token created in the Sinum web panel.

## How this project was made

This integration was written with AI assistance (Claude by Anthropic): API spec analysis, the device catalog generator, the code and the tests. Scope, design decisions and testing on real Sinum installations are handled by eZero, an authorized Sinum installer. Every release passes automated tests covering all device types from the API documentation plus data captured from a real central unit.

## License

MIT, see [LICENSE](LICENSE). "Sinum" and "TECH Sterowniki" are trademarks of their respective owners.

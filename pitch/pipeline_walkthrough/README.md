# Przepływ klatki krok po kroku — wizualna prezentacja (1 slajd = 1 krok)

Wszystkie slajdy powstały bezpośrednio na prawdziwej **klatce #360** (`t = 12.00 s`) z nagrania `au_ambulance_freeway.mp4` (`1280×720`, `30 FPS`, `1188` klatek) oraz aktualnego kodu `ai/evd/pipeline.py`.

**Zmierzone metryki na `au_ambulance_freeway.mp4`:**
- `F1 = 0.486` (`Precision = 0.459`, `Recall = 0.515`)
- `FPR = 14.5%` | `TTAL = 1.67 s` | `lightbar_box_2d = 81.9%`
- Klatka #360: `EMERGENCY 95% | 3.3 Hz blue/red | receding`

---

## Slajd 1 / 7 — Krok 0: Surowa klatka wejściowa (VA-API Decode na iGPU)

![Krok 0 - surowa klatka z kamery](slide_01_input.png)

- **Co tu wchodzi:** surowa klatka `1280×720` z nieznanego pliku MP4 wraz z **prawdziwym timestampem** (`t = 12.00 s`) — nigdzie w systemie nie zakładamy stałych 30 FPS.

---

## Slajd 2 / 7 — Krok 1: Detekcja pojazdów (YOLO11n 960 px INT8 na iGPU)

![Krok 1 - detekcja YOLO11n](slide_02_detect.png)

- **Zadanie sieci neuronowej:** wyłącznie odpowiedzieć **„gdzie są pojazdy”** (`car`, `bus`, `truck`, `motorcycle`).
- **Dlaczego 960 px INT8:** rozdzielczość 960 px znajduje ~2× więcej dalekich pojazdów niż 640 px, a kwantyzacja INT8 w OpenVINO (`gvadetect`) działa błyskawicznie na Intel iGPU.

---

## Slajd 3 / 7 — Krok 2: Śledzenie obiektów (IouTracker na CPU)

![Krok 2 - tracking pojazdow](slide_03_track.png)

- **Stałe ID w czasie:** `IouTracker` łączy boxy między klatkami (IoU + odległość środków dla małych boxów), wygładza drgania ramki (`smooth = 0.6`) i utrzymuje zgubiony pojazd przez `1.0 s`.

---

## Slajd 4 / 7 — Krok 3: Analiza pulsu światła w siatce 24×12 (CPU, NumPy — serce systemu)

![Krok 3 - analiza pulsu swiatla](slide_04_flash.png)

1. **ROI poruszające się z pojazdem (lewy górny):** górne 60% ramki + 25% nad dach — ruch własnego auta automatycznie się kasuje.
2. **Siatka 24×12 (prawy górny):** każda komórka oceniana osobno (max-pooling + dylatacja 3×3). Na cyjan podświetlone komórki spełniające test pulsu.
3. **Mapy HSV + białe rdzenie (lewy dolny):** wykrywamy czerwony i niebieski (cyjan–fiolet) oraz prześwietlone białe środki LED tylko w otoczeniu koloru.
4. **Sygnał w oknie 1.2 s (prawy dolny):** wyraźny puls `3.3 Hz` z głębokim wygaszeniem (`≥70%`).

---

## Slajd 5 / 7 — Krok 4: Rozpoznanie typu pojazdu (ev_v6 / OpenCLIP na NPU)

![Krok 4 - rozpoznanie typu na NPU](slide_05_npu_type.png)

- **Odciążenie iGPU:** model na **Intel NPU** ocenia wygląd pojazdu (`ambulance: 0.95` → niższy próg alarmu `0.50`, zwykłe auta wymagają `0.75`).

---

## Slajd 6 / 7 — Krok 5: Fuzja, maszyna stanów, lightbar 96×48 i ruch (CPU)

![Krok 5 - fuzja, lightbar i ruch](slide_06_fusion.png)

- **Ciasna belka (`lightbar_box_2d`, lewa strona):** drobna siatka **96×48** wycina same rdzenie lamp (`8 px` wysokości na klatce #360).
- **Maszyna stanów + `EvidenceCounter` (prawy górny):** `NONE → SUSPECT → CONFIRMED → HOLD` + wszystkie 4 filtry anty-pułapkowe `[OK]`.
- **Kierunek ruchu (prawy dolny):** regresja pola ramki w czasie daje `RECEDING`.

---

## Slajd 7 / 7 — Krok 6: Finalne wyjście (H.264 MP4 na iGPU + JSONL dla jury)

![Krok 6 - finalne wyjscie H.264 i JSONL](slide_07_output.png)

- **Wideo H.264 (`vah264enc` na iGPU):** czytelny banner `EMERGENCY VEHICLE ACTIVE`, ramka pojazdu, cyjanowa belka `LIGHTBAR`, etykieta `EMERGENCY 95% | 3.3 Hz blue/red | receding`, wykres pulsu na żywo oraz licznik FPS w rogu + dokładny kontrakt JSONL.

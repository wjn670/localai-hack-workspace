# Przepływ klatki krok po kroku — wizualna prezentacja (1 slajd = 1 krok)

Wszystkie slajdy powstały bezpośrednio na prawdziwej **klatce #645** (`t = 21.52 s`) z najnowszego wyjścia `outputs/daytime_test/pl_przepuszczanie_karetki.mp4` oraz aktualnego kodu `ai/evd/pipeline.py`.

---

## Slajd 1 / 7 — Krok 0: Surowa klatka wejściowa (VA-API Decode na iGPU)

![Krok 0 - surowa klatka z kamery](slide_01_input.png)

- **Co tu wchodzi:** surowa klatka `1920×1080` z nieznanego pliku MP4 wraz z **prawdziwym timestampem** (`t = 21.52 s`) — nigdzie w systemie nie zakładamy stałych 30 FPS.
- **Pułapki w tym kadrze:** przed nami stoi BMW z włączonymi czerwonymi światłami STOP, po prawej ciężarówka, po lewej billboard i auta z naprzeciwka — a karetka (`AMBULANS`) miga w tle.

---

## Slajd 2 / 7 — Krok 1: Detekcja pojazdów (YOLO11n 960 px INT8 na iGPU)

![Krok 1 - detekcja YOLO11n](slide_02_detect.png)

- **Zadanie sieci neuronowej:** wyłącznie odpowiedzieć **„gdzie są pojazdy”** (`car`, `bus`, `truck`, `motorcycle`).
- **Dlaczego 960 px INT8:** rozdzielczość 960 px znajduje ~2× więcej dalekich pojazdów niż 640 px, a kwantyzacja INT8 w OpenVINO (`gvadetect`) działa błyskawicznie na Intel iGPU.
- **Oszczędzanie zasobów:** w spoczynku detektor działa co 2. klatkę; gdy cokolwiek stanie się podejrzane — na każdej klatce. Billboardy i otoczenie od razu odpadają.

---

## Slajd 3 / 7 — Krok 2: Śledzenie obiektów (IouTracker na CPU)

![Krok 2 - tracking pojazdow](slide_03_track.png)

- **Stałe ID w czasie:** `IouTracker` łączy boxy między klatkami (IoU + odległość środków), wygładza drgania ramki (`smooth = 0.6`) i rysuje historię ruchu każdego pojazdu.
- **Odporność na oślepienie:** jeśli silny błysk koguta na chwilę oślepi YOLO, tracker utrzymuje ID pojazdu do `1.0 s` (`max_age_s`), żeby nie zgubić historii pulsu.

---

## Slajd 4 / 7 — Krok 3: Analiza pulsu światła w siatce 24×12 (CPU, NumPy — serce systemu)

![Krok 3 - analiza pulsu swiatla](slide_04_flash.png)

1. **ROI poruszające się z pojazdem (lewy górny):** bierzemy górne 60% ramki + 25% nad dach — ruch własnego auta automatycznie się kasuje.
2. **Siatka 24×12 (prawy górny):** każda komórka jest oceniana osobno (z max-poolingiem 3×3 odpornym na drgania ramki). Na cyjan podświetlone są komórki, które przeszły test pulsu.
3. **Mapy HSV + białe rdzenie (lewy dolny):** wykrywamy czerwony i niebieski (cyjan–fiolet) oraz prześwietlone białe środki LED **tylko** w otoczeniu koloru (zwykłe reflektory nie przechodzą).
4. **Sygnał w oknie 1.2 s (prawy dolny):** **niebieski** kanał ostro spada do zera (`depth = 90% ≥ 70%`) w rytmie **2.5 Hz** (przedział `1.8–13 Hz`), podczas gdy stałe światło czerwone nie wygasa.

---

## Slajd 5 / 7 — Krok 4: Rozpoznanie typu pojazdu (ev_v6 / OpenCLIP na NPU)

![Krok 4 - rozpoznanie typu na NPU](slide_05_npu_type.png)

- **Odciążenie iGPU:** drugi, lekki model działa na **Intel NPU** i ocenia, czy wykryty pojazd wygląda jak karetka/straż/policja (`ev_v6: ambulance = 0.87`).
- **Dwa progi zamiast twardej blokady:**
  - rozpoznany pojazd uprzywilejowany → niższy próg pewności (`0.50`),
  - zwykłe/nierozpoznane auto (np. nieoznakowana policja) → wyższy próg (`0.75`).
- **BMW na pierwszym planie:** nierozpoznane jako EV + stałe światła STOP bez pulsu = **zero alarmu**.

---

## Slajd 6 / 7 — Krok 5: Fuzja, maszyna stanów, lightbar 96×48 i ruch (CPU)

![Krok 5 - fuzja, lightbar i ruch](slide_06_fusion.png)

- **Ciasna belka (`lightbar_box_2d`, lewa strona):** drobna siatka **96×48** szuka rdzeni lamp (≥70% amplitudy) w jednym paśmie wysokości — ramka obejmuje samą belkę, bez poświaty.
- **Maszyna stanów + `EvidenceCounter` (prawy górny):** `NONE → SUSPECT → CONFIRMED → HOLD`. Licznik wymaga `0.30 s` ciągłego dowodu (wycina chwilowe zakłócenia) i łagodnie opada (brak migotania alarmu). Wszystkie 4 filtry anty-pułapkowe (maska, wysokość, odbicia w szybie, wspólne lampy) przeszły `[OK]`.
- **Kierunek ruchu (prawy dolny):** regresja pola ramki w czasie daje `RECEDING` (karetka odjeżdża → skrzyżowanie wraca do normalnego cyklu świateł; `APPROACHING` włączyłoby zieloną falę).

---

## Slajd 7 / 7 — Krok 6: Finalne wyjście (H.264 MP4 na iGPU + JSONL dla jury)

![Krok 6 - finalne wyjscie H.264 i JSONL](slide_07_output.png)

- **Wideo H.264 (`vah264enc` na iGPU):** czytelny banner `EMERGENCY VEHICLE ACTIVE`, ramka pojazdu, cyjanowa belka `LIGHTBAR`, etykieta `EMERGENCY 61% | 2.5 Hz blue/red | receding`, wykres pulsu na żywo oraz licznik FPS w rogu.
- **Kontrakt JSONL:** dokładnie jedna linia na każdą klatkę z polami `emergency_active`, `confidence`, `box_2d` i `lightbar_box_2d` w oryginalnych współrzędnych pikseli.

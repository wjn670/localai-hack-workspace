# Scenariusz mówiony (~3 minuty) — PULSE

Otwórz [index.html](index.html) w dowolnej przeglądarce (Chrome / Edge / Firefox).
- `←` / `→` / `Spacja` — zmiana slajdu
- `F` — pełny ekran na projektor
- `N` — włącza/wyłącza podpowiedź mówcy na dole ekranu (wyłącz przed projektorem!)

> **Przed wyjściem na scenę:** w pliku `pitch/deck/index.html` na **Slajdzie 5** zamień myślniki `-` w obu tabelkach na realne liczby z `eval/score.py` (zbiór `test`) i `demo.sh` (laptop Intela).

---

## Slajd 1 — Hook (~20 s)
> „Większość zespołów dzisiaj uczy YOLO rozpoznawać karetkę na pojedynczej klatce. Problem? Zaparkowana karetka z wyłączonymi światłami to **nie** jest alarm. A nieoznakowany radiowóz na sygnale — **jest**. Różnica jest w **czasie**, nie na zdjęciu. Dlatego zbudowaliśmy **Pulse** — system wykrywania aktywnych pojazdów uprzywilejowanych w 100% lokalnie na Intel Core Ultra.”

## Slajd 2 — Demo na żywo (~60–90 s)
*(Przełącz na wideo / `./run.sh`, miej pod ręką nagrany backup)*
> „Zobaczmy, jak system myśli na prawdziwym nagraniu. Zwróćcie uwagę na cztery rzeczy:
> 1. Karetka przechodzi płynnie ze stanu `SUSPECT` w `CONFIRMED` — widzimy rosnącą pewność i zmierzoną częstotliwość błysków w Hz oraz wykres pulsu w rogu.
> 2. Cyjanowa ramka `LIGHTBAR` obejmuje samą belkę świetlną — i co ciekawe, nie mamy do niej osobnego detektora.
> 3. System podaje kierunek ruchu: `approaching` oznacza zieloną falę na skrzyżowaniu, `stationary` ostrzeżenie o wypadku, a `receding` powrót do normalnego ruchu.
> 4. Zobaczcie BMW przed nami — ma włączone czerwone światła STOP i zero fałszywego alarmu. Wszystko leci lokalnie w czasie rzeczywistym na DL Streamerze i OpenVINO.”

## Slajd 3 — Pod maską: puls światła (~30 s)
> „Jak to działa? YOLO11n w 960 px INT8 mówi nam tylko **gdzie są pojazdy**. Dla każdego auta wycinamy okolice dachu w siatce 24×12 i obserwujemy ją w oknie 1.2 sekundy na prawdziwych timestampach.
> Spójrzcie na wykres w prawym dolnym rogu: niebieski kogut spada o 90% między błyskami w rytmie 2.5 Hz. Stałe czerwone światło stopu nie spada — więc od razu odpada. To działa na dowolnym FPS i w każdym kraju: niebieskie w Polsce, czerwono-niebiesko-białe w USA.”

## Slajd 4 — Fuzja, lightbar i Intel Core Ultra (~30 s)
> „Gdy pojazd miga, dokładniejsza siatka 96×48 wyłapuje same rdzenie lamp — stąd ciasny `lightbar_box_2d` bez poświaty. Licznik dowodów pilnuje, żeby alarm nie mrugał, a filtr odbić sprawdza, czy światło jedzie razem z autem.
> Całość rozłożyliśmy na cały układ Intel Core Ultra: **iGPU** robi dekodowanie, YOLO11n INT8 i H.264, **NPU** ocenia wygląd pojazdu (obniżając próg dla rozpoznanych karetek, ale nie blokując nieoznakowanej policji), a **CPU** liczy nasz puls w `gvapython`.”

## Slajd 5 — „Próbowaliśmy go zepsuć” + liczby (~45 s)
> „Nie zgadywaliśmy, co działa. Zebraliśmy realne nagrania z ponad 7 krajów — dzień, noc, deszcz i trudne pułapki: kierunkowskazy, światła stopu, odbicia w szybie, karetki bez świateł.
> Na zbiorze roboczym `tune` ręcznie oceniliśmy ponad 1 200 alertów. Okazało się, że większość błędów to odbicia w szybie — zrobiliśmy na to osobny filtr, a pomysły, które w testach A/B psuły wynik, bezlitośnie wywaliliśmy.
> Liczby po prawej są w 100% uczciwe — pochodzą z zablokowanego zbioru `test`, którego algorytm nigdy nie widział, oraz z naszego benchmarku na laptopie Intela.” *(przeczytaj 2–3 najważniejsze liczby z tabelek)*

## Slajd 6 — Domknięcie (~15 s)
> „Zwykła kamera na skrzyżowaniu, zero bajtów w chmurze, pełna prywatność i działanie offline — wszystko lokalnie na Intel Core Ultra. Dziękujemy, chętnie odpowiemy na pytania!”

---

## Slajdy 7–9 — Backup na Q&A
Nie pokazuj ich w głównej części — przeskocz na nie dopiero, gdy jury zapyta o:
- **Slajd 7:** szczegóły detektora YOLO11n 960 px INT8,
- **Slajd 8:** tracking i zasłonięcie pojazdu (`IouTracker`),
- **Slajd 9:** rolę NPU (`ev_v6` / OpenCLIP) i nieoznakowaną policję.

# Notatki prelegenta

Te same notatki są w prezentacji: klawisz `N` pokazuje je pod slajdem. Plik jest wygenerowany z `index.html`.

Sterowanie: strzałki lub spacja = dalej, `F` = pełny ekran, `N` = notatki. Slajdy zapasowe są za ostatnim slajdem, tylko na pytania.

Łącznie ok. 5 minut (z demo).

## 1. Karetka na zdjęciu to jeszcze nie alarm.

(ok. 20 s) Zacznij spokojnie, bez wstępu o zespole. „Wykrycie karetki na zdjęciu jest łatwe. Problem w tym, że karetka stojąca bez świateł to nie jest alarm, a nieoznakowany radiowóz z włączonym kogutem już tak. Tę różnicę widać dopiero w czasie, a nie na pojedynczej klatce. Dlatego zbudowaliśmy Pulse.”

## 2. Różnica nie jest w wyglądzie, tylko w czasie.

(ok. 30 s) „Nie uczyliśmy sieci rozpoznawać karetek na zdjęciach. Pytamy o coś innego: czy na tym pojeździe coś miga jak kogut? Kogut zapala się i gaśnie kilka razy na sekundę i wtedy prawie całkiem ciemnieje. Kierunkowskaz miga wolniej i na pomarańczowo, światło stopu w ogóle nie gaśnie, a reklama nie jest przyczepiona do auta. Te różnice da się zmierzyć.”

## 3. Demo na żywo

(60–90 s) Najważniejsza część. Uruchom ./run.sh na laptopie Intela albo nagranie zapasowe. Prowadź wzrok jury po kolei: 1) karetka najpierw pojawia się jako podejrzana, potem dostaje czerwoną ramkę z pewnością i częstotliwością błysków, 2) turkusowa ramka obejmuje samą belkę świetlną na dachu: to dodatkowy wynik, o który prosi regulamin, 3) samochody obok, z włączonymi światłami stopu, nie dostają żadnej ramki, 4) w prawym górnym rogu widać, z jaką prędkością liczy cały pipeline. Nie mów o kierunku ruchu: nie pokazujemy go już na nagraniu.

## 4. Sieć mówi, gdzie patrzeć. O alarmie decyduje puls.

(ok. 40 s) „Sieć YOLO mówi nam tylko, gdzie są pojazdy. O alarmie decyduje nasza analiza w czasie. Górną część każdego pojazdu dzielimy na siatkę 24 na 12 pól i obserwujemy ją przez ostatnie 1,2 sekundy. Pole liczy się jako błysk dopiero wtedy, gdy przejdzie wszystkie testy z prawej. Na wykresie widać niebieski kogut: spada prawie do zera kilka razy na sekundę. Z tych samych pikseli wyznaczamy ramkę belki świetlnej, bez osobnej sieci.”

## 5. Lokalny model wizyjno-językowy sprawdza, czy migający pojazd wygląda na uprzywilejowany.

(ok. 30 s) „W dzień połysk lakieru i cienie drzew też potrafią migać na niebiesko. Dlatego dodaliśmy drugą opinię: lokalny model wizyjno-językowy CLIP, uruchomiony na NPU. Gdy coś miga, pytamy go, czy pojazd wygląda jak karetka, wóz strażacki albo radiowóz. Model jest gotowy, niczego go nie uczyliśmy. Na naszych nagraniach odciął około połowy fałszywych alarmów, a w dzień około 60%.”

## 6. Każda część układu robi to, w czym jest najlepsza.

(ok. 30 s) „Cały pipeline działa w Intel DL Streamer, a każdy model w OpenVINO. Każda część układu ma swoje zadanie: zintegrowana grafika dekoduje wideo, znajduje pojazdy i koduje wynik, NPU uruchamia model wizyjny, procesor śledzi pojazdy i analizuje błyski. Na laptopie organizatorów osiągamy od 31 do 46 klatek na sekundę, czyli więcej niż prędkość samego nagrania.”

## 7. Każdą zmianę mierzyliśmy, zanim ją zostawiliśmy.

(ok. 40 s) „Każdą zmianę mierzyliśmy, zanim ją zostawiliśmy. Członkowie zespołu ręcznie ocenili ponad tysiąc pojazdów z alarmami na nagraniach z kilku krajów, a my porównywaliśmy z tym każdą wersję. Rzeczy, które wyglądały dobrze w teorii, ale pogarszały wynik, wyrzuciliśmy.” Jeśli przed prezentacją zostanie uruchomiony zbiór testowy (12 nagrań, nigdy nie używanych do strojenia), dopisz jego wynik ustnie albo podmień liczby w tabeli.

## 8. Zielona fala dla karetki na każdym skrzyżowaniu, bez chmury.

(ok. 20 s) „Pulse może działać na każdym skrzyżowaniu na zwykłej kamerze i laptopie. Obraz nie wychodzi z urządzenia, więc nie ma problemu z prywatnością ani z kosztami chmury, a system działa też bez internetu. Kolejne kroki to dźwięk syreny i ruch pojazdu względem otoczenia. Dziękujemy.”

## Zapasowy: wykrywanie pojazdów

Zapasowy, na pytanie o wykrywanie pojazdów: gotowy YOLO11n trenowany na zbiorze COCO, w rozdzielczości 960 px (znajduje około dwa razy więcej dalekich pojazdów niż 640 px), skwantowany do INT8 i uruchamiany na zintegrowanej grafice przez gvadetect.

## Zapasowy: śledzenie

Zapasowy, na pytanie o śledzenie i zasłonięcia: każdy pojazd dostaje stały numer (łączenie po nakładaniu się ramek albo po odległości środków dla małych ramek). Gdy błysk na chwilę oślepi detektor, ślad trwa jeszcze do sekundy, więc historia błysków się nie gubi.

## Zapasowy: format wyniku

Zapasowy, na pytanie o format wyniku: jedna linia JSON na każdą klatkę, dokładnie w formacie z regulaminu, plus ramka belki świetlnej jako zadanie dodatkowe. Gdy alarmu nie ma, lista pojazdów jest pusta.

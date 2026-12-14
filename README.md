# Śrem BUS Data

Centralne źródło rozkładów projektu Śrem BUS, gotowe do ręcznej publikacji w formacie Android v1. Dane oczekują na potwierdzenie warunków ponownego wykorzystania. [Źródła i status praw](DATA_LICENSE.md).

## Format i walidacja

`timetable.json` zawiera sześć tablic. `metadata.json` zawiera wersję, datę przygotowania ze strefą, zakres dat obowiązywania, źródła, liczniki i SHA-256 dokładnych bajtów rozkładu. Daty są włączne. Czasy są liczbą minut od początku dnia kursowania w `Europe/Warsaw` i mogą przekraczać 1440. Kolejność przejazdu wynika z `sequence`. Pętle mogą wielokrotnie odwiedzać ten sam przystanek.

Schematy i walidator w `tools/timetable_importer/` pochodzą z kontraktu v1 aplikacji Android, z rewizji `3992322`. Walidacja plików publikacji sprawdza dodatkowo limity importera Androida oraz zgodność ZIP z osobnymi JSON. Python 3.11+ wystarczy.

```text
python -m unittest discover -s tools/timetable_importer/tests -v
python tools/timetable_importer/validator.py <timetable.json> --metadata <metadata.json>
python validate_release.py docs --allow-empty
```

CI uruchamia testy syntetyczne. Sprawdza też, czy `docs` jest w stanie przed publikacją albo zawiera kompletny i poprawny zestaw trzech plików. Workflow nie tworzy artefaktów i nie uruchamia procesu publikacji.

## Przygotowanie wydania lokalnie

1. Zweryfikuj linie, przystanki i kursy względem oficjalnych materiałów. Użyj stabilnych identyfikatorów. Nanieś wyłącznie potwierdzone daty i wyjątki kalendarzowe.
2. Przygotuj parę z eksportera lub szablon metadanych z polami `schemaVersion` (wartość `1`), `scheduleVersion`, `generated`, `dateRange` i `sources`. Dla `generated` użyj np. formy `YYYY-MM-DDTHH:MM:SSZ` lub odpowiednika z przesunięciem UTC. Jeśli metadane zawierają już `sha256` i `recordCounts`, narzędzie wymaga zgodności tej pary z oryginalnym plikiem.
3. Uruchom polecenie z katalogu repozytorium. Katalog nadrzędny wyjścia musi istnieć, a sam katalog wyjściowy ma być nowy i poza repozytorium.

   ```text
   python prepare_release.py --timetable ../prywatne/timetable.json --metadata ../prywatne/metadata.json --output ../wydanie-lokalne
   python validate_release.py ../wydanie-lokalne
   ```

   Dla aktualizacji dodaj `--previous docs` albo wskaż lokalny katalog z poprzednimi JSON. Narzędzie zachowuje bajty rozkładu i wartości dat, liczy SHA-256 i rekordy oraz tworzy `rozklad.zip` zawierający dokładnie oba JSON w katalogu głównym. `release-report.json` zestawia dodane, usunięte i zmienione rekordy według stabilnych kluczy dla wszystkich sześciu kolekcji. Raport zostaje lokalnie.
4. Sprawdź raport, źródła, zgodność praw i import na urządzeniu z Androidem. Raport pokazuje decyzję, jaką aplikacja podejmie względem wskazanej poprzedniej wersji. Identyczną sumę i zakres dat traktuje jako `IDENTICAL`. Dla zmienionych danych starszy czas przygotowania daje `OLDER`, a równy daje `CONFLICT`. Aplikacja porównuje daty przygotowania.

## GitHub Pages i pierwsza publikacja

1. Administrator włącza Pages w **Settings → Pages → Build and deployment**. W **Source** wybiera **Deploy from a branch**, następnie `main` i `/docs`, po czym zapisuje ustawienia. [Konfiguracja GitHub Pages](https://github.com/xazax222/Srem-BUS-Data/settings/pages).
2. Sprawdź [stronę główną](https://xazax222.github.io/Srem-BUS-Data/). Przed pierwszym wydaniem wyświetla status przygotowywania bazy i odsyła do oficjalnej strony komunikacji. Adresy plików zwracają wtedy 404.
3. Dopiero po potwierdzeniu praw i ręcznej akceptacji przez właściciela skopiuj wyłącznie `metadata.json`, `timetable.json` i `rozklad.zip` do `docs/`. Otwórz PR, sprawdź wynik walidacji, a następnie właściciel zatwierdza scalenie na `main`. Do czasu jego zgody nie umieszczaj rzeczywistego rozkładu w publicznym repozytorium, PR ani artefaktach. Plików JSON po przygotowaniu paczki nie edytuj.
4. Po wdrożeniu sprawdź wersję i źródła na stronie. Pobierz oba JSON z Pages i sprawdź je walidatorem. Sprawdź też pobrany ZIP w aplikacji.

Adresy plików po zatwierdzonej publikacji:

- [Metadane JSON](https://xazax222.github.io/Srem-BUS-Data/metadata.json)
- [Rozkład JSON](https://xazax222.github.io/Srem-BUS-Data/timetable.json)
- [Rozkład ZIP](https://xazax222.github.io/Srem-BUS-Data/rozklad.zip)

# V75-oddsbot 🐎

Bevakar varje V75-omgång, sparar odds och streck med jämna mellanrum och larmar
när en häst får en stor svängning: blir hårt spelad, driver ut, tappar eller
ökar kraftigt i streck, eller stryks. Boten följer både ATG-poolen och Unibets
fasta odds, och larmar även när de två skiljer sig mycket åt.

## Datakällor

**ATG** (`www.atg.se`): V75-lopp, V75-streck och poolens vinnarodds från ATG:s
öppna racinginfo-API. ATG är navet: därifrån vet boten vilka lopp som ingår.

**Unibet** (`www.unibet.se/racing`): Unibets egna *fasta* vinnarodds på samma
lopp. De sätts av en spelbolagstradare, inte av poolen, och rör sig ofta före
poolen när det kommer in pengar eller information. Unibet visar dessutom
öppningsoddset, så rörelsen sedan öppning syns redan första gången boten tittar.

Unibets sida är en JavaScript-app, så boten öppnar den i en huvudlös webbläsare
(Playwright), som en vanlig besökare, och läser oddsen som sidan själv laddar.
Unibets lopp-id räknas fram från ATG:s data (bana, loppnummer och planerad
starttid), och startnumren är desamma hos båda.

Att Unibet inte har något officiellt API betyder att det kan sluta fungera om de
bygger om sajten. Går Unibet inte att nå fortsätter boten med bara ATG-data.
Automatisk hämtning kan strida mot Unibets villkor: håll uppdateringarna glesa
och använd det för eget bruk.

## Kom igång

```bash
pip install -r requirements.txt
playwright install chromium     # webbläsaren som läser Unibets odds
cp config.example.toml config.toml
python -m v75bot demo          # testkör på simulerad data
python -m v75bot run           # bevaka varje V75 kontinuerligt
```

Övriga kommandon:

| Kommando | Vad det gör |
|---|---|
| `python -m v75bot poll` | Hämtar en snapshot nu och analyserar (bra för cron) |
| `python -m v75bot report [--game ID]` | Skriver en HTML-rapport till `rapporter/` |
| `python -m v75bot games` | Listar sparade omgångar |

`run` hittar själv nästa V75 och tätar uppdateringarna mot spelstopp:
varje timme mer än ett dygn innan, var 20:e minut, var 10:e, var 3:e och till
sist varje minut den sista kvarten. Efter spelstopp letar den upp nästa omgång.

Alternativ med cron (varje lördag 08–16:30, var 5:e minut):

```
*/5 8-16 * * 6  cd /sökväg/v75-oddsbot && python -m v75bot poll
```

## Starta automatiskt på Windows

Dubbelklicka på `starta-bot.bat` för att starta boten. Vill du att den startar
av sig själv när datorn slås på:

1. Högerklicka på `starta-bot.bat` → **Skapa genväg**.
2. Tryck **Windows + R**, skriv `shell:startup` och tryck Enter.
3. Flytta genvägen till mappen som öppnas.

## Så hittas svängningarna

För varje häst jämförs senaste mätningen både mot **första mätningen** och mot
**förra mätningen**:

* **ATG-odds**: larm vid minst `odds_pct` % ändring sedan start eller
  `fast_odds_pct` % sedan förra mätningen.
* **Unibets fasta odds**: larm vid minst `fixed_pct` % ändring sedan Unibet
  öppnade loppet, eller `fast_odds_pct` % sedan förra mätningen.
* **Unibet mot poolen**: båda räknas om till vinnarchans i procent av loppet
  (så att Unibets marginal och poolens avdrag inte stör). Larm när chansen
  skiljer med faktor `div_ratio` eller mer. "UNIBET TROR MER" betyder att
  Unibet har kapat oddset mer än poolen, vilket ofta är en tidig signal.
* **Justerat mot loppet** (gäller både ATG och Unibet): när en häst blir hårt spelad stiger oddsen på alla
  andra i loppet, och en strykning sänker alla. Den rörelsen (loppets median)
  räknas bort, så bara hästar som verkligen avviker larmar.
* **V75-streck**: larm vid minst `streck_pp` procentenheters ändring, eller
  `streck_rel_pct` % relativ ändring för hästar med minst `min_streck` %.
* **Små pooler ignoreras.** Tidigt i veckan har vinnarpoolen bara några tusen
  kronor, så en enda insats kan flytta ett odds från 2 till 20. ATG-odds räknas
  först när loppets vinnarpool passerat `min_win_pool` kr, och streck när
  V75-poolen passerat `min_v75_pool` kr. Jämförelser "sedan start" utgår från
  första mätningen med tillräckligt stora pooler. Odds 99,99 betyder att ingen
  satsat på hästen än och räknas inte.
* **Strykningar** larmas direkt.
* Hästar över `max_odds` ignoreras, eftersom rörelser bland rena skrällar mest är brus.
* Samma larm skickas inte igen, om inte rörelsen fortsatt minst ett halvt
  tröskelvärde till i samma riktning.

Rapporten visar dessutom **Streck/chans**: V75-strecket delat med vinnarchansen
enligt vinnaroddsen. Under 0,6 = *understreckad* (möjligt spelvärde på V75),
över 1,6 = *överstreckad*.

## Larm till mobilen

Fyll i `[notify]` i `config.toml`:

* **Discord**: Serverinställningar → Integrationer → Webhooks → kopiera URL.
* **Telegram**: skapa en bot hos @BotFather, ta token och ditt chat-id.

## Tester

```bash
pip install pytest && python -m pytest -q
```

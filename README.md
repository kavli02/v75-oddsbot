# V75-oddsbot 🐎

Bevakar varje V75-omgång, sparar odds och streck med jämna mellanrum och larmar
när en häst får en stor svängning: blir hårt spelad, driver ut, tappar eller
ökar kraftigt i streck, eller stryks.

## Datakälla

V75 är ett poolspel. Unibets V75 spelas i samma pool som ATG:s, så vinnarodds
och V75-streck är desamma oavsett var du spelar. Boten hämtar därför data från
ATG:s öppna racinginfo-API (`source = "atg"`). Det är stabilare än att skrapa
Unibets sajt, som renderas med JavaScript och kan blockera automatiska anrop.

Har du en egen källa (t.ex. en Unibet-skrapa) kan den skriva det enkla
JSON-formatet som beskrivs i `v75bot/sources.py`, och sedan använder du
`source = "json"`.

## Kom igång

```bash
pip install -r requirements.txt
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

## Så hittas svängningarna

För varje häst jämförs senaste mätningen både mot **första mätningen** och mot
**förra mätningen**:

* **Vinnarodds**: larm vid minst `odds_pct` % ändring sedan start eller
  `fast_odds_pct` % sedan förra mätningen.
* **Justerat mot loppet**: när en häst blir hårt spelad stiger oddsen på alla
  andra i loppet, och en strykning sänker alla. Den rörelsen (loppets median)
  räknas bort, så bara hästar som verkligen avviker larmar.
* **V75-streck**: larm vid minst `streck_pp` procentenheters ändring, eller
  `streck_rel_pct` % relativ ändring för hästar med minst `min_streck` %.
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

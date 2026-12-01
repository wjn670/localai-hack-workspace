# Marking alerts (C and D)

Tell the detector what it got right and wrong. Needs Python and git; Windows, macOS or Linux.

## First time: one line in the terminal, inside your repo folder
Windows (PowerShell):

    git fetch origin; git worktree add ../evd-label backend; ..\evd-label\label.cmd

macOS or Linux:

    git fetch origin && git worktree add ../evd-label backend && bash ../evd-label/label.command

It makes a second folder `evd-label` next to your repo (your own work stays untouched) and starts.

## Later
Open the `evd-label` folder and double-click **`label.cmd`** (Windows) or **`label.command`** (macOS).

The first run asks in the black window: are you C or D, and the link to the shared clips folder.
Then the browser opens once and your clips follow one after another:

| Key | Meaning |
|---|---|
| 1 | real emergency vehicle with its lights on |
| 2 | false: brake or tail light |
| 3 | false: reflection or shadow (sun on paint, glass, sky) |
| 4 | false: turn signal, hazard, amber beacon |
| 5 | false: sign, billboard, traffic or street light |
| 6 | false: light of another vehicle |
| 7 | false: something else (write it in the note) |
| ↓ ↑ | next / previous without marking |
| s | slow motion |
| Enter | save: the marks are sent and the next clip appears |

- The yellow box plays in a loop. The cyan box is what the program took for a lamp: look there.
- Not sure? Skip with ↓. A missing mark is better than a wrong one.
- Missed emergency vehicle: click its grey box (or pause and drag a rectangle), then 1.
- Leave the black window open while you work. Closing it stops; start again to continue.
- C and D get different clips. `python backend/label.py --list` shows what is left.

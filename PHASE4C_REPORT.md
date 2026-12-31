# Phase 4c report: polish

*File names in this report are neutral stand-ins: the real files are not named, and the
synthetic files in `tests/fixtures/` have the same names and layouts.*

![The window after Phase 4c](docs/phase4c_window.png)

*Offscreen screenshot: the three synthetic PPMS files from `tests/fixtures/` added with one "Add file to plot"
(silently), the second active, with its formula (dotted) and its fit of one branch
(dashed), both in that dataset's orange. New: toolbar, Help menu, session and Export
buttons in the File box, "Import settings…" in the Datasets box. Made again in the housekeeping step.*

## What was built (items as numbered in the request)

1. **Fit/formula colour.** The fit curve is drawn dashed and thicker (2.2) and the
   formula curve dotted, both in the colour of their dataset; residuals too. No
   hard-coded red any more. With one file and no own colour that is matplotlib's first
   colour (the same blue as the data); with several files the dataset's cycle colour.
2. **Adding files.**
   * One file (Add file… / File > Add file to plot… with one file chosen): the import
     dialog opens for it, already filled in by a matching preset or by detection.
     OK adds it ("Remember for this pattern" works); Cancel adds nothing.
   * Several files at once (multi-select or drop): presets and detection, no dialog.
     The dialog opens only for a file that cannot be read with the detected settings
     (it says why at the top) or that reads with warnings (then the file is already
     in; Cancel keeps it as read). Binary or empty files and files whose X kind does
     not fit are reported as errors (a dialog cannot help with them).
   * "Import settings…" for any dataset: button in the Datasets box and right-click
     menu on a dataset (also "Remove" there).
   * The status bar lists what was added and what not, e.g. `Added scan2.csv,
     xrd_pattern.xy (3 files in the plot). Not added: odd.txt.`
3. **Dates vs numbers.** The automatic switch stays; the note now reads e.g.
   `X of sps_log.csv switched to 'AV Pyro top (°C)' to match the numbers on the
   plot's X axis.` It is in the status bar when the file is added, and it stays in the
   messages under the Axes box (blue, ℹ) and in the plot's status line for as long as
   that dataset is visible and still has that X.
4. **Opening sessions.** A `*.plotlab.json` opens as a session from Open… / File >
   Open data file… (the file dialog now offers "Data files and sessions"), by drag
   and drop, and as the command-line argument (`python -m plotlab x.plotlab.json`,
   `plotlab.sh x.plotlab.json`). Dropping data files works as before (first file
   opens a new plot, the others are added, now silently as in item 2). A session
   dropped together with other files opens alone (status bar says the rest was not
   added). "Add file to plot" refuses a session with a message. The title shows the
   session file name, `*` for unsaved changes.
5. **Menus.** File: Open data file…, Add file to plot… | Open session…, Save
   session, Save session as… | Export plot…, Export data…, Export fit report… |
   Reset settings…, Quit. Help: How to use PlotLab (F1), a small window with 10
   numbered lines (open, columns, plot type, formula, fit, datasets, sessions,
   export, zoom, settings). A toolbar (text buttons with tooltips that name the
   shortcut): Open data file, Add file to plot | Open session, Save session | Export
   plot, Export data | How to use PlotLab. File dialogs say what they do ("Export
   plot: choose the file", "Locate the missing data file (…)", "Add files to the
   plot", "Import settings: x.csv (add to the plot)").
   **5b.** In the File box: Open…, Import settings… / Open session…, Save session /
   Save session as…, Export… (menu: plot, data, fit report). Shortcuts as before:
   Cmd+O, Cmd+S, Shift+Cmd+S (Ctrl on Linux), Shift+Cmd+O open session, Shift+Cmd+A
   add file, Cmd+E export plot. "Save session" writes to the current session file
   and asks for a name the first time.
6. **Start script.** `plotlab.sh` (executable) activates `.venv` next to it and runs
   `python -m plotlab "$@"`; without a `.venv` it says so. `[project.scripts] plotlab`
   was already there (Phase 2) and is unchanged.
7. **README.** "Quick start" at the top (install, start, open a file, save a session,
   where settings and presets are stored, tests), then "Features"; the detailed notes
   follow unchanged (plus small updates).

## How to run
```
cd ~/Documents/plotlab
./plotlab.sh                       # or: .venv/bin/python -m plotlab [file or session]
.venv/bin/python -m pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## Verified by automated tests (751 in total, 22 more than after Phase 4b)
* `tests/test_gui_polish.py` (18, offscreen window): a session opened via the
  data-file path, by a drop event, and as a command-line argument (`app.start`); a data
  file as argument; dropping data files as before; adding a session refused; one added
  file goes through the import dialog (title, file), Cancel adds nothing, "Remember"
  in that dialog saves a preset; several files added silently (no dialog, status
  line); an unreadable text file among several opens the dialog with the reason and is
  left out on Cancel while the others are added; a binary file among several gives an
  error, no dialog; Import settings… from the context menu and from the button; the X
  switch note in the status bar and the messages; toolbar entries, tooltips and the
  Open/Save/Save as shortcuts; File box buttons and the Export menu, "Save session"
  asking only the first time, `*` in the title; the help window (title, 8–10 lines,
  topics), menus File and Help; the fit curve in the window has the dataset colour.
* `tests/test_datasets.py` (+1): fit (dashed, thicker), formula (dotted) and residuals
  in the dataset colour, with one file, with an own colour and with several files; no
  red anywhere.
* `tests/test_start_script.py` (3): `plotlab.sh` is executable, bash syntax OK, passes
  the arguments, clear message without `.venv`; the `plotlab` entry point.
* `tests/test_gui_session.py`: the File menu entries and their groups (separators).

## Checked by hand only
* `./plotlab.sh tests/fixtures/xrd_pattern.xy` starts the app (offscreen, ran 4 s without
  error) and the screenshot above. Not clicked by a person: the real dialogs (file
  dialogs, colour dialog, right-click menu), double-clicking `plotlab.sh` in Finder,
  F1.

## Decisions I made
* **Open… stays without the import dialog** (as in Phases 1–4b; "do not break
  single-file use"). Only "Add file to plot" with one file opens it. See question 1.
* **Cancel in the add dialog** = the file is not added. For a file that was already
  added and read with warnings, Cancel keeps it as read.
* **"Not recognised"** = reading with the detected (or preset) settings fails; plus
  "has a warning" = the loader reported warnings. Binary and empty files are errors.
* **Dropping several files** keeps the old meaning: the first file starts a new plot,
  the rest are added. A dropped session opens alone.
* **Toolbar** shows an icon and the text on each button (follow-up after your answer,
  see the end);
  Export fit report is in the File menu and the Export… button but not in the
  toolbar, to keep it short.
* **The fit line** is 2.2 wide (data 1.5, formula 1.8).
* Messages under the Axes box are now HTML-escaped (a column name with `<` showed
  wrongly before).

## Follow-up: toolbar icons (after your answers)
* Every toolbar button now has an icon next to its text
  (`docs/toolbar_icons.png`). No new package was needed: the icons come from Qt
  itself. On Linux the desktop's icon theme is used where it has the icon, otherwise
  Qt's own; on macOS Qt's own. The help button always uses Qt's question-mark icon.
* Open… stays without the import dialog, as you decided.

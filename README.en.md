# Happy Moments

[简体中文](README.md) · English

Was there a happy moment today you’d like to remember? Keep a local journal of the moments that mattered, whether you spent them on your own or with others. Write about what happened once, then add a note for each person who was there. The relationship map lets you revisit those moments and see who shared them.

Happy Moments works offline and needs no account. Your journal is saved in a SQLite database on your computer. The current app interface is in Simplified Chinese.

## Getting started

### 64-bit Windows

Download `Happy-Moments-v0.1.0-windows-x64.exe` from GitHub Releases and double-click it. The launcher opens your journal in your browser. Use the launcher to reopen the journal, find your data folder, or quit. The executable comes with its runtime and creates an empty journal on first launch.

### Run from source

Install **Python 3.10 or later**. On Windows, select the option to add Python to PATH during installation.

**Windows.** Extract the full source folder and double-click `run.bat`. It creates a virtual environment, installs dependencies, makes a **幸福日记** shortcut in the project folder, and opens your browser. You can use either the shortcut or `run.bat` on later launches. Run `run.bat` again if you move the project or need to recreate the shortcut.

**macOS and Linux.** Run the launcher script from a terminal in the project folder.

```sh
bash run.sh
```

The launcher prints the browser address. It tries `http://127.0.0.1:5000` first and selects an available port if needed. Keep the terminal open while using the journal. Press `Ctrl+C` in the terminal to stop it. If the Windows shortcut minimized the terminal, open it from the taskbar.

You can also set up the virtual environment manually.

```powershell
# Windows PowerShell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

```sh
# macOS or Linux
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Use the virtual environment’s Python to choose a port or start without opening a browser.

```sh
python app.py --port 5001
python app.py --no-browser
```

The first option chooses an exact port. The second starts the local server and leaves it to you to open the browser address.

## Writing an entry

| Field | How it works |
| --- | --- |
| Date | Starts with today’s date on your computer. You can change it before saving. Dates are stored as `YYYY-MM-DD`. |
| Title | Optional, up to 100 characters. Without a title, shared moments use the names of the people present, and solo moments get a short title drawn from the entry. |
| Who was there? | Add any people who shared the moment. Each can have a separate note of up to 10,000 characters. You can also record someone’s presence without writing a note. Leave the list empty for a solo moment. |
| Happiness rating | Optional positive whole number. With Privacy Mode on, individual ratings appear as feeling descriptions. Turn it off to see the original numbers. |
| Entry | Required, up to 10,000 characters. Leading and trailing whitespace is trimmed on save. |

Choose a name from your existing list or type a new one. Each person can appear once in a moment. The app keeps the first spelling it saves and uses Unicode NFKC normalization and case folding to match names. For example, `Alice`, `alice`, and ` Alice ` refer to the same person.

You can edit the date, title, text, and people associated with an entry. Changes appear in the calendar, on people’s pages, and in the relationship map. When you delete an entry, its links to the people who shared it are removed. The names remain available for future entries.

## Exploring the journal

- **Home.** See a daily reflection that changes with the local date, your entry and people counts, your total happiness, and links to the main views.
- **Dashboard.** See your happiness ranking and distribution, recent moments, and moments with the highest ratings. You can also browse by person.
- **Happiness trend.** View daily totals and entry counts for the past 7, 30, or 365 days. Select a point to open that date in the calendar. The chart and the overall totals include private moments.
- **Calendar.** Switch between week, month, and year views. Select a date to see its entries. Double-click it to start a new entry for that date.
- **Relationship map.** Gold nodes represent moments, and green nodes represent people. Size and color reflect the recorded happiness. In Privacy Mode, the map shows moment titles and keeps people’s nodes connected while hiding their names.
- **Happiness word cloud.** The app finds positive words in journal text and personal notes. Select a word to read the passages where it appeared. A word’s size reflects how many different moments it appears in.
- **Privacy Mode.** On by default at each launch. Mark a moment private while writing it or from its detail page. With the mode on, the app masks that moment’s text with a blurred placeholder. Its date, names, and feeling descriptions can still appear in the journal. Search and the word cloud use the currently visible text.
- **Feeling ranges.** Open Edit Mode beside the Privacy Mode control to choose which descriptions represent which numeric ranges. The upper bound is included in its range. The next range starts one number higher, and the final range has no upper bound.
- **Rankings.** People are ranked by their total happiness. Moments are ranked by the happiness recorded for each one. Both rankings include private moments. Solo moments count toward your journal totals and can appear among the highest-rated moments.
- **Recent moments and people.** Browse all entries in reverse date order, or open a person’s page to revisit your shared moments and their calendar.
- **PDF timeline.** Export from a person’s page to get a chronological diary of your shared moments, feeling descriptions, and personal notes. PDF timelines include the original text of private moments. On Windows, the export looks for a compatible Chinese system font.

## Data, backups, and exports

The first launch creates `kindness.sqlite3` in your user data folder. The app runs on `127.0.0.1` for personal use. The database and backups are stored locally in unencrypted SQLite files.

| Platform | Default data folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\HappyMoments` |
| macOS | `~/Library/Application Support/HappyMoments` |
| Linux | `~/.local/share/happy-moments`, or `happy-moments` under `XDG_DATA_HOME` if set |

An existing source checkout continues to use its own `data/kindness.sqlite3` if that file exists. The Windows executable uses the user data folder by default. Open the data folder from the Windows launcher or check the data location shown at the bottom of the journal.

**Back up.** Use the database backup link at the bottom of the app to download a complete SQLite snapshot. Turn off Privacy Mode before downloading a complete backup that includes private moments. The app creates a separate `before-v` backup when it upgrades an older database.

**Restore or move to another computer.** Download a backup on the old installation. On the destination computer, restore it as follows.

1. Find the destination data folder and close the app. Press `Ctrl+C` if running from source in a terminal.
2. Keep a copy of the destination’s existing `kindness.sqlite3`, if present.
3. Copy your backup into that data folder and name it `kindness.sqlite3`.
4. Restart the app and check your entries.

Use the same steps when moving from an older source installation to the Windows executable. The app can upgrade older databases to schema version 5. If it reports a zero or negative rating in a legacy database, correct that entry in the older version and keep a backup before trying again.

**Export.** JSON and CSV are available from the footer. With Privacy Mode on, these formats mask private entry text. JSON groups each moment’s participants in its `participants` array. CSV has one row per participant, or one row for a solo moment. Rows from the same moment share an `entry_id`. The participant’s rating is in `score`, and the moment’s total is in `event_score`. Use a full SQLite backup for restoring a journal.

**Use a different data folder.** Set `KINDNESS_DATA_DIR` to an absolute path for the process you launch. To move a journal, close the app, copy the database to the new folder, and start the app with the new setting.

```powershell
# Windows PowerShell
$env:KINDNESS_DATA_DIR = 'D:\KindnessData'
.\.venv\Scripts\python.exe app.py
```

```sh
# macOS or Linux
KINDNESS_DATA_DIR="$HOME/KindnessData" .venv/bin/python app.py
```

## Development and packaging

Happy Moments uses Flask, Jinja, SQLite, ReportLab, and plain HTML, CSS, and JavaScript. The Windows launcher uses Tkinter.

| File or directory | Purpose |
| --- | --- |
| `app.py` | Flask routes, app setup, and database migrations |
| `desktop.py` | Windows executable launcher |
| `journal_store.py`, `journal_feelings.py`, `journal_titles.py` | Entry storage, feeling descriptions, and generated titles |
| `journal_pdf.py`, `happiness_words.py` | PDF timelines and positive-word matching |
| `templates/`, `static/` | Jinja templates, styles, scripts, and icons |
| `tests/` | Automated tests using isolated databases |
| `packaging/` | Windows build and clean source archive scripts |

Run the tests with the virtual environment’s Python from the project folder.

```sh
python -m unittest discover -s tests -v
```

`create_app()` accepts a `DATABASE` setting so tests can use a temporary SQLite file. POST requests require a CSRF token. For schema changes, use `SCHEMA_VERSION` and `PRAGMA user_version`, then test the migration against a backup copy.

Run these PowerShell commands from the project folder to build the Windows executable and source archive.

```powershell
python -m pip install -r requirements.txt PyInstaller==6.22.3
.\packaging\build-windows.ps1
python packaging/archive-source.py dist/Happy-Moments-source.zip
```

The source archive contains program files, both READMEs, and tests. The build bundles the application and its assets. Personal databases, backups, and local shortcuts stay outside the release. Upload the executable from `dist/HappyMoments.exe` to GitHub Releases as `Happy-Moments-v0.1.0-windows-x64.exe` for the `v0.1.0` release.

## Troubleshooting

- **Python is missing.** Install Python 3.10 or later and reopen the terminal. On Windows, check that you added Python to PATH.
- **The first source launch cannot install dependencies.** Check your internet connection, then rerun the launcher or install `requirements.txt` using the virtual environment’s Python.
- **The Windows source shortcut stopped working.** Run `run.bat` from the project’s current location to recreate it.
- **The browser cannot connect.** Check the address and port printed by the launcher, and make sure the launcher or terminal is still running. If you chose a busy port, try `python app.py --port 5100`.
- **Your existing journal looks empty.** Check the data location in the footer. Compare it with the old installation’s path and any `KINDNESS_DATA_DIR` setting.
- **The date looks wrong.** Check your computer’s date and time zone. A new form takes its default date from the computer when opened.

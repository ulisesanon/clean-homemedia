# Backups

The server backs up its database **every night at 3:30** and keeps the last
**14 nights**. Nothing is sent anywhere: the backups are files on your own
computer, and optionally a second copy on another drive.

## What's in a backup (and what isn't)

The database holds everything that can't be rebuilt: **accounts and
passwords, each person's watch progress and "watched" marks, hidden titles,
the catalog with its TMDB details, requests, and Live TV channels**.

Not included, because it can be rebuilt or is too big:
- **Your videos.** Keep your own copy of your media drive.
- Converted (HLS) copies and cached posters: made again when needed.
- **Your `.env` file** (the database password and API keys). Copy it
  somewhere safe once, for example your password manager. A backup can't be
  restored into a database whose password you've lost.

## Before the first start: make the folder

The installers (`install.sh`, `install-windows.ps1`) do this for you; this
section is for installing by hand.

The backup container runs as your user (not as root), so the files belong
to you. Make the folder yourself once, before starting the server, or
Docker makes it as root and the container can't write there:

```bash
mkdir -p backups
```

(On the Mac that's all. On a Linux server your account must be user number
1000, the usual first account; check with `id -u`.)

## Where the backups are

In the `backups` folder next to `docker-compose.yml`, one file per night:

```
backups/mediaserver-20261204-033000.dump
```

The name is the date and time it was made. They're never uploaded to GitHub.
To put them somewhere else, create the folder and add `BACKUP_HOST_PATH=/path/to/folder` to `.env`. On another drive, use a folder *inside* the drive (for example `/mnt/backupdrive/media-server-backups`), never the drive's own mount point. The installer never creates that folder and stops if it's missing, which catches the usual case of an unplugged drive. It can't prove the drive is plugged in, though (a folder of the same name could exist on the system disk), so check after the first night that the backup file shows up on the drive.

To see them and check the nightly run is working:

```bash
ls -lh backups   # or your BACKUP_HOST_PATH folder, e.g. ls -lh /mnt/backupdrive/media-server-backups
docker compose logs backup | tail -n 5
```

A healthy log ends with a line like `saved /backups/mediaserver-… (312 KB)`
and `next backup in 23 h 58 min`. A line starting with `FAILED` means that
night's backup didn't happen (the earlier ones are untouched); the usual
cause is the database being stopped at 3:30.

**Make a backup right now** (for example before updating):

```bash
docker compose run --rm backup once
```

Backups run at 3:30 in the container's clock, which is UTC unless you add
`TZ=America/Los_Angeles` (your zone's name) to `.env`. `BACKUP_TIME=04:00`
changes the time and `BACKUP_KEEP=30` keeps more. If the computer is asleep
at that time (a Mac with the lid closed), the backup runs when it wakes.

## A second copy on another drive (recommended)

A backup on the same disk as the database disappears with that disk. To keep
a copy on an external drive or a second disk:

1. Make a folder on that drive and put a marker file in it. The marker tells
   the backup to copy only when the drive is really there (an unplugged
   drive leaves an empty folder behind that would otherwise look fine):

   ```bash
   mkdir -p /Volumes/Backup/media-server-backups
   touch /Volumes/Backup/media-server-backups/.media-server-backups
   ```

   On Linux the drive is usually under `/mnt` or `/media`, for example
   `/mnt/backup/media-server-backups`.
2. Add the folder to `.env`:

   ```
   BACKUP_COPY_HOST_PATH=/Volumes/Backup/media-server-backups
   ```

3. Apply it: `docker compose up -d`. Then test: `docker compose run --rm backup once`
   should end with `second copy saved`.

Each night the new backup is copied there too, and the same number is kept.
If the drive is unplugged that night, the log says `no second copy` and the
copy on the computer is still made. Nights the drive missed aren't copied
later; the next backup made with the drive plugged in is (so to fill the
gap, plug it in and run `docker compose run --rm backup once`).

## Restore a backup

Use this when something went wrong with the database (for example a bad
update, or everyone's progress disappeared). It replaces the database's
contents with the backup's.

1. Pick the backup from **before** the problem: `ls backups`.
2. Save what's there now, in case you change your mind:

   ```bash
   docker compose run --rm backup once
   ```

3. Stop the parts that use the database, keeping the database itself running:

   ```bash
   docker compose stop backend frontend backup
   ```

4. Load the backup (replace the file name with yours):

   ```bash
   docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --single-transaction' < backups/mediaserver-20261204-033000.dump
   ```

   It prints nothing when it works. (`--clean` replaces the current tables;
   `--single-transaction` makes it all-or-nothing: if anything goes wrong,
   the database is left exactly as it was.)
5. Sign everyone out, so no one keeps access from before the backup was
   made (for example someone whose password you changed since):

   ```bash
   docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "DELETE FROM user_sessions;"'
   ```

6. Start everything again:

   ```bash
   docker compose up -d
   ```

Sign in and check your progress and people are back. Videos added after the
backup was made are found again by the next library check (within a few
minutes), but their watch progress from after that date is gone.

## Restore onto a new computer

If the computer died and you're starting again:

First copy the newest good backup somewhere **outside** both backup
folders (for example the desktop), and keep that copy until the restore has
worked. The server's backup clean-up only touches its own folders, so this
copy is always safe. Then:

1. Install the server on the new computer as in [install.md](install.md),
   with your **saved `.env`** (it has the database password the backup
   needs):
   - **Mac and Linux:** get the code, put the saved `.env` in the
     `clean-homemedia` folder, then run `./install.sh` (it keeps the
     password and updates the rest).
   - **Windows:** run `install-windows.ps1` once. Then in the Ubuntu window,
     in `~/clean-homemedia`, empty the brand-new database with
     `docker compose down -v` (nothing is in it yet) and copy your saved
     `.env` over the new one. Then run `install-windows.ps1` again the same
     way as the first time (right-click → **Run with PowerShell**).

   If the saved `.env` has a `BACKUP_HOST_PATH` or `BACKUP_COPY_HOST_PATH`
   line from the old computer, check those folders exist on the new one
   (or delete the lines) before running the installer.

   The installer starts the server, so the (empty) database exists. Don't
   create the first account. Pause the nightly backup until the restore is
   done, so it can't save the empty database and clean up a good file:
   `docker compose stop backup`.
2. Copy that backup into the
   backups folder: the `BACKUP_HOST_PATH` folder from your saved `.env`, or
   `backups` inside `clean-homemedia` if that line isn't there. (If the database won't start, see
   ["Database won't start"](troubleshooting.md#database-wont-start-unused-mountvolume-postgresql-19).)
   **Copy** it, don't move it.
3. Follow "Restore a backup" above, **skipping its step 2** (there's nothing
   to save in the empty database, and that extra backup could make the
   nightly clean-up delete an older file). Your accounts come back with it,
   so sign in with your old password. Then turn the nightly backup back on:
   `docker compose start backup`.
4. Check `MEDIA_HOST_PATH` points at your videos (the installer asks); the library check matches files by
   their path inside the media folder, so keeping the same folder layout
   keeps everyone's watch progress attached to the right videos.

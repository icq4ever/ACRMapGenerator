# The game on another PC

Draw and build on one PC, and have step 8 (Install) put the stages in the game on another PC of the same network.
Steps 1 to 7 do not need the PC with the game; step 8 needs it on, in remote mode.

## Once

On the PC with the game:

1. Install the app, the **same version** as on the PC you draw on.
2. Install PowerShell 7: `winget install --id Microsoft.PowerShell --source winget`.
3. Start remote mode: **ACR Map Generator (remote mode)** in the Start menu, or `acr-map-generator --remote`. It is a
   console with this PC's address, a pairing key and what it does. Windows may ask to let it through the firewall: allow
   it on private networks.

Its window is not needed there. As it starts, remote mode makes what an install needs of the game's files and is missing:
it reads the game's mappings (**the game opens, then closes by itself**) and extracts its base files. With the game open,
it waits until it is closed. What it cannot make it says: a game's folder that is not found in the Steam libraries is
given with `--game <folder>`, and the builder's work folder, on the game's drive, with `--work <folder>`. Both are kept.

On the PC you draw on, in **Settings, The game on another PC**: Find the PC, choose it, type or paste the key, Pair. If it is not
in the list, type the address that the console shows.

This is done once: both PCs remember it, also after a restart. The key is needed only to pair another app, and stays the
same at each start. For a new one: `acr-map-generator --remote --regenerate-pairing-key`. The apps already paired stay
so (Settings on the PC with the game, Unpair, takes one away).

## Then

Start remote mode on the PC with the game, and use 8 · Install as usual: it shows that PC's requirements and what is
installed there. The step is then violet, with that PC's name at its top and on **Install all**. The status bar always shows that PC: green when it is connected, red when it does not answer, is no longer
paired or has another version of the app. Closing the console stops remote mode, and an install going on with it.

- The project must be saved. Its files are copied to the other PC, and after that only those that changed. A transfer
  cut short goes on where it was.
- An install goes on there if the connection is lost or the app is closed; the app finds it again, with its log.
- Closing the console stops the builder with it, but for the last step, which writes in `~mods`: that one finishes, and
  no other install starts until then.
- When the two versions differ, nothing is installed: update the older one.
- A stage of the PC with the game, or of another paired app, that has the same name in the game is never replaced.
- **Test play** opens the game on the other PC, at the stage. The cars and the variants are those of the game there; what
  you choose is kept on the PC you draw on. Steam must be installed there, and someone signed in to Windows.
- The 3D view's ground in the game's own textures, its trees, houses, plants, stones, roadside and rally items: the PC with
  the game reads them when the view first asks for them, and they are copied to the PC you draw on, where they stay for
  when the other one is off. After an update of the game they are read and copied again.
- After an update of the game, its mappings are of another version and its base files changed: remote mode sees it as it
  starts and before each install, and makes them again. To have them made again anyway: `acr-map-generator --remote
  --refresh-game-data`.

On the command line, `install` and `uninstall` act on the other PC too, and say so. `game-files` finds and reads the files of the
game there ([game-files.md](game-files.md)), and keeps what it read on both PCs.

To install on this PC again, uncheck **Install on ...** in Settings. The pairing stays.

## The copies

They are in the builder's work folder, `acr/remote/`, and are needed while their stages are in the game. Nothing deletes
them by itself. On the PC with the game, the app's Settings lists them with their size: take their stages out of the
game, then delete the copy. The apps paired are listed there too, with Unpair.

## What is open on the network

Remote mode listens on TCP port 47600 (another: `--port`) and announces itself on the local network (mDNS,
`_acrmapgen._tcp`) with the PC's name and the app's version. It is meant for a home network: do not open the port to the
internet.

- The connection is encrypted (TLS 1.3). Pairing checks the key on both sides without sending it, and ties it to that
  PC's certificate; an app that finds another certificate later sends it nothing.
- The key is 8 letters and digits, slow to try (scrypt), so that it cannot be found from what the two PCs exchange. It is
  kept on the PC with the game, for its user only, and pairs any app until it is regenerated. After Unpair, regenerate it
  too when someone else knows it. An app not paired can only read the version and try to pair.
- A paired app can send a project's files, install, take out and check its own stages, open the game at one of them, take out
  stages whose Stage IR is gone, read any file of the installed game (only those in its own paks, by their name there), and
  nothing else: no command, no other folder or file of that PC. Still, the builder runs on what it sends: pair only your
  own PCs, as what is read of the game is for you only.

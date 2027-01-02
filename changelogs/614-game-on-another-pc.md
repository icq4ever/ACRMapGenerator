### Added

- **The game on another PC** (#614): draw and build on one PC, and have 8 · Install put the stages in the game on another
  of the same network. There, the same version of the app runs in remote mode (Start menu, or `acr-map-generator
  --remote`): a console with its pairing key. In Settings, The game on another PC finds it and pairs with it. Only the
  files that changed are sent, and an install goes on if the connection is lost. Test play opens the game there. Pairing is
  done once, and the status bar always shows whether that PC is connected. 8 · Install says on which PC it installs, and
  takes another colour when it is not this one. The app's window is not needed on the PC with
  the game: remote mode reads the game's mappings and extracts its base files by itself, again after a game update. The command line's
  `install` and `uninstall` go there too. How: docs/remote-mode.md.

### Fixed

- **8 · Install: Cancel pressed just as a step started did not stop it**: the step ran to its end first.

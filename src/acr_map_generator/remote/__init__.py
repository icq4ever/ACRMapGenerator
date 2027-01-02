"""Step 8 with the game on another PC: `acr-map-generator --remote` on the PC with the game, and the app that draws, which
sends it the stages and has it install them.

On the PC with the game:
- server.py: the program (console, HTTPS server); discovery.py announces it on the local network (mDNS);
- identity.py: its certificate, and the apps paired with it; pairing.py: the key typed once, and its proofs;
- service.py: what a paired app can ask for, a closed list; the work is install.installer.Installer's, on copies;
- copies.py: the copies of the other PCs' projects, <builder work folder>/acr/remote/<app>/<project>/.

In the app that draws:
- client.py: the PC paired with, and the connection to it, whose certificate must be the one it paired with;
- installer.py: RemoteInstaller, the same calls as install.installer.Installer, and RemoteJob, an install followed.

files.py is for both: which files of a project go, and their content's hashes.

Compatibility: GET /hello, and the version in it, must stay as they are, so that any two versions can tell each other
apart. The rest may change with the app's version: two versions that differ do nothing together (client.differs).
"""

APP = "acr-map-generator"  # what /hello answers with
PROTOCOL = 1
PORT = 47600

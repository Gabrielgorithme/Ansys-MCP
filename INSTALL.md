# Install guide: Claude + Ansys (Workbench, Mechanical, Fluent)

After this, you can ask Claude to work in Ansys for you. For example: "set up a 2D channel flow in Fluent and
solve it", or "what's the max stress in my Mechanical model?". It takes about 5 minutes.

## What you need first

- **Windows** with **Ansys** installed. It was tested with Ansys Student 2026 R1; the full version should work too, but hasn't been tested.
- **The Claude desktop app**, signed in. The website (claude.ai in a browser) can't do this; it has to be
  the app. Download it from https://claude.ai/download if you don't have it.

You do **not** need to install Python or anything else. The installer uses the Python that comes with Ansys.

---

## Step 1: Download

1. Open https://github.com/Gabrielgorithme/Ansys-MCP
2. Click the green **Code** button, then **Download ZIP**.

## Step 2: Extract the ZIP

1. Go to your **Downloads** folder.
2. **Right-click** `Ansys-MCP-main.zip`, choose **Extract All...**, then click **Extract**.
3. A new folder `Ansys-MCP-main` opens.

> Don't double-click the ZIP and run the file from inside it. Extract it first, or the installer stops and
> tells you to.

## Step 3: Run the installer

1. In the extracted folder, **double-click `install.bat`**.
2. If a blue **"Windows protected your PC"** window appears: click **More info**, then **Run anyway**.
   Windows shows this for any script downloaded from the internet.
3. A black window opens and goes through 4 steps. Wait until it says **All done!**
4. Press any key to close it.

The installer:
- copies the files to `C:\Users\<your name>\Ansys-MCP`. **Don't move or delete that folder**, because
  Claude runs the tools from there. You can delete the ZIP and the `Ansys-MCP-main` folder in Downloads.
- adds two tools to Claude: `ansys` (Workbench + Mechanical) and `fluent`. Your Claude settings are
  backed up first.
- creates a desktop shortcut called **Ansys Workbench + Claude**.

## Step 4: Restart Claude properly

1. Find the **Claude icon next to the clock** (bottom right of the screen; click the small **^** arrow if
   you don't see it).
2. **Right-click** it and choose **Quit**. Closing the window with the X is **not** enough.
3. Open Claude again.

## Step 5: Check it works

1. In Claude, open **Settings → Developer**. You should see `ansys` and `fluent` in the list.
2. Start a **new chat**.
3. Type: `run fluent_status`. Claude should answer that it isn't connected to Fluent yet. That means it's
   working.

---

## How to use it

### Fluent

Easiest way: just ask Claude, for example *"launch Fluent in 2D and read my case
C:\...\mycase.cas.h5"*. Claude opens Fluent itself. It takes about 40 seconds.

If you'd rather open Fluent yourself first, type this line in the Fluent console (the text box at the bottom
of the Fluent window), replacing `YOURNAME` with your Windows user name:

```
/server/start-grpc-server "C:/Users/YOURNAME/AppData/Local/Temp/claude_fluent_server_info.txt"
```

Then tell Claude: *"connect to my Fluent"*.

### Workbench / Mechanical

**Always open Workbench with the "Ansys Workbench + Claude" shortcut** on your desktop. If you open Workbench
the normal way, Claude can't talk to it. Then ask Claude things like *"what's in my Workbench project?"* or
*"solve the Mechanical model and show me the stress"*.

---

## If something goes wrong

| Problem | Fix |
|---|---|
| `ansys` / `fluent` not in Settings → Developer | You didn't fully quit Claude. Quit from the icon next to the clock, then reopen. |
| They're listed but show an error | Click them to see the error, take a screenshot and send it to whoever sent you this link. |
| Claude says Workbench isn't reachable | Close Workbench and reopen it with the **Ansys Workbench + Claude** shortcut. |
| Fluent closes straight away with "Unexpected license problem" | The Student licence allows only **one Fluent at a time**. Close the other Fluent first. |
| Claude says Fluent is "busy" | A calculation is running. Wait, or ask Claude to stop it ("interrupt the solve"). |
| Claude says Fluent is "not answering" | Look at the Fluent window: an error box is probably open. Click **OK**. |
| The installer says "No Python found" | Ansys isn't installed in the usual place. Send a screenshot to whoever sent you this link. |

To uninstall: delete the folder `C:\Users\<your name>\Ansys-MCP` and the desktop shortcut. Claude then lists
`ansys` and `fluent` as failed in Settings → Developer. That's harmless; to remove them completely, click
**Edit Config** there, delete their two blocks, save, and restart Claude.

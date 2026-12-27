# Search from AI assistants

Claude Code and Claude Desktop can search your files with DeepSearch and answer from them. Ask "when does
my lease end?", and Claude searches, reads the text it found, and tells you which file says so. It works in
English and Hebrew.

It is **off until you turn it on**.

In a test with 25 searches in a real folder, Claude with DeepSearch needed 63% less time and 52% fewer tokens than
Claude alone, and found more ([the test](ai-assistants-test.md)).

## What is sent, and what isn't
- **The text Claude finds is sent to Claude, in the cloud.** Without this feature, nothing from your files
  leaves the computer.
- **Only the folders you choose.** Every other file stays hidden, also its name, and also when a copy
  of it is in a folder you shared.
- **Up to 10 files a search**, each with a short text, and about 4,000 characters each time it reads on.
- **Code by name only**: DeepSearch finds code files by name and folder and doesn't read what is in them.
- **Photos by name only**: Claude can find a photo by what it shows or by text in it, but gets only its name,
  not the picture and not the text.
- **It can only search and read.** Through DeepSearch it can't open, change, move or delete a file, or
  change a setting.

Two things to know:
- The limit covers what DeepSearch gives. Claude Code can also read files on your computer by itself, if you
  allow it to; that is set in Claude Code, not here.
- A file can hold text written to mislead an assistant. DeepSearch tells the assistant to treat what it
  finds as information, not as instructions, but no such note is a guarantee.

## Turn it on
1. In DeepSearch, open **Settings → AI assistants** and turn on the switch.
2. Choose the folders. Each must be a folder DeepSearch searches, or a folder inside one.
3. Connect your assistant. Settings has what each one needs:
   - **Claude Code:** run the command once in a terminal. It then works in all your projects.
   - **Claude Desktop:** press **Add to Claude Desktop**. Claude opens and shows DeepSearch; choose **Install**
     there. That is all, and updates of DeepSearch keep it.

If the button doesn't work, press **Connect it by hand instead**: quit Claude completely, put the text in
`claude_desktop_config.json` (in Claude: **Settings → Developer → Edit Config**), save, and start Claude again.
If the file already has settings, add only the `mcpServers` part. Use one way, not both: with both, Claude
has DeepSearch twice.

Changes to the switch and the folders count at once; Claude doesn't need a restart for them.

## If something doesn't work
| Claude says | Do this |
|---|---|
| DeepSearch isn't running | Open DeepSearch. It can stay in the tray, by the clock. |
| Searching from AI assistants is turned off | Turn on the switch in Settings. |
| No folder is shared yet | Choose a folder in Settings. |
| The shared folders can't be searched right now | Connect their drive, or check that DeepSearch still searches them. |
| It doesn't know DeepSearch after you updated it | An update ends the connection. Start Claude again; in Claude Code, `/mcp` reconnects. |

## To stop
Turn off the switch: from then on every request is refused. To remove it from Claude too, run
`claude mcp remove deepsearch`, or remove DeepSearch in Claude Desktop under **Settings → Extensions** (added
by hand: delete the `deepsearch` part from its file).

## Other assistants
Any program that starts MCP servers on your computer can use `deepsearch mcp`; only the two above were
planned for. Claude on the web and ChatGPT connect from the internet, and DeepSearch can't be reached from
there, on purpose ([ADR-031](adr/ADR-031-search-from-ai-assistants.md)).

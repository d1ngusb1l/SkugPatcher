@NAME@ @VERSION@ - Skullgirls 2nd Encore
https://github.com/d1ngusb1l/SkugPatcher
Playing online: both players need the same version of this mod with the same
patches on, or the match can desync. Turn every patch off before you play
someone who does not have it.

INSTALL OR UPDATE
This mod needs SkullLoader, a separate project that is not in this zip:
https://github.com/Skullgirls-Communitys-Cut/SkullLoader
1. Close the game and open the Skullgirls folder (Steam: right-click
   Skullgirls > Manage > Browse local files).
2. If you already use SkullLoader, keep it. Otherwise download its
   CoreMessaging.dll and put it in that folder, next to SkullGirls.exe.
3. Copy the mods folder from this zip into the same folder.
4. Delete mods\StarBar.lua, mods\AssistC4.lua and their folders if you have
   them. Both patches are now inside this mod.
5. Start the game from Steam. data02 does not need to be cleared, and what
   you had on or off stays that way.

THE PATCH WINDOW
Before the game starts, a window lists every patch by character. Tick what
you want and press Play. Your choice is kept for the next launch.
- The box beside a character turns all of that character's patches on or off.
- Every patch has tags. "Show" lists only the patches with one tag, and the
  two buttons beside it turn all of those on or off:
    Default      on out of the box
    Optional     off until you tick it
    Reversion    brings back how a move worked before a game update
    Rework       part of a larger redesign of a character
    New move     a move the game does not have
    Extra buff   an optional buff
    Custom       made with the patch maker, unless its maker chose other tags
- Red means a conflict: the line below the list says which patches cannot be
  used together and why. Play works again once one of them is off.
- Some patches need another one. If it is off, the patch is red too: it lacks
  what it needs, or it collides with the original move the other one replaces.
- Only Play starts the game. Closing the window quits without starting it, and
  what you ticked since the last Play is not kept.
- Untick "Show this window at every launch" to skip it. To get it back,
  double-click mods\@NAME@\PatchWindow.exe. It also works while the game is
  closed; the choice counts from the next launch.

PLAY WITH A FRIEND
Online, both players need the same patches on. To share yours:
1. Press "Copy setup" and paste the line into a chat.
2. Your friend copies the whole line, up to the word "end", and presses
   "Paste setup". This sets their patches like yours and says which patch
   files they do not have, or have in another version.
3. Both of you press Play.
The match code in the window stands for every patch that is on and its files.
If both of you see the same code, you have the same patches. The undizzy
display does not count, because it changes nothing in a match.

LAUNCH OPTIONS
"Launch options..." in the window lists the start options the game itself
has, such as debug keys, fullscreen or replays. Tick what you want, press OK
and then Play. They are added to the ones set in Steam and stay on until you
untick them, also when the patch window is skipped.
- Debug keys only work in training mode and replays.
- "Also add" is for options that are not in the list.
- Options of SkullLoader (-originalgame, -reinstall) only work in Steam.
They are kept in mods\@NAME@\launch-options.txt. log.txt lists the ones
the game used, and says if you have to click the game window first to use
the keyboard.

BY HAND
Everything can also be set by hand in mods\@NAME@\settings.txt.
mods\@NAME@\log.txt says what happened at the last launch.

ADD OR REMOVE A PATCH FILE
Every patch is one .patch file in mods\@NAME@\patches, named after its
character. Put a new one there and start the game, and the window marks it as
New. Characters are always rebuilt from the original in data01, so nothing in
data02 has to be cleared. To leave a patch out, turn it off in the window.
Deleting its file also takes it out, and the window no longer lists it.

MAKE YOUR OWN PATCH
Double-click mods\@NAME@\PatchMaker.exe. Pick a character and a move, change
numbers, give the patch a name and save it. The next time you start the game
it is in the window like any other patch. To share it, send the .patch file.
- "Common values" has damage, hitstun, blockstun, reactions, startup, active,
  recovery and the size of the hitbox. "All values" has every other number.
- "Hitboxes" shows the pictures of the move with its boxes. Drag a box to move
  it, or pull its edges. "Show" hides or shows the sprite and each kind of box.
  "The whole hit" moves the hitboxes of every pose of a hit together. Click the
  timeline to jump to a moment, use the mouse wheel to zoom, and Undo or Ctrl+Z
  to go back.
- "Start from" opens the numbers inside an installed patch. Changes to a big
  patch need that patch to be on. Changes to a small one are saved as a copy
  that replaces it.
- Conflicts with the installed patches are listed while you type, and saved in
  the patch. You can save a patch that has conflicts.
- "Tags" are what the patch window lists the patch under. Type your own with
  commas between them, or use "Pick..." to add and remove the usual ones.
- "Open a patch..." continues with a patch you made before.
- It cannot add new moves, cancels, inputs or animations.

OTHER MODS THAT CHANGE THE SAME CHARACTER
Only one mod can change a character. If another mod already did, the window
shows that character in red. Tick "Replace the other mod's ..." to use this
mod's version for that one character. Everything else in data02 stays.

BIG BAND'S NEW SUPER (214KK)
Big Band can be counter hit for all 32 frames of landing recovery.
To use 214KK in the air, enable Air Rising Super-Sonic Jazz alongside
Rising Super-Sonic Jazz. The air option is off by default.

Its voice line is added to two of the game's sound files. The first launch
makes private copies of them in data02, so it takes longer and uses about
600 MB of disk space.

THE SMALL SCRIPTS IN MODS
These change only the running game's memory, never the game files, and check
the game version first. Each writes a .log file that says whether it is on.
mods\SkugMovesSystem.lua        negative undizzy drains gradually
mods\SkugUndizzyDisplay.lua     undizzy number under HITS
mods\SkugReverseDirections.lua  Valentine's orange vial (type C)
mods\SkugShadowRotation.lua     super shadows of Annie's aimed air beam
mods\SkugStarBar.lua            the meter for Annie's Star Bar

REMOVE
1. Press "Turn all off" in the window, then Play, then close the game.
2. Delete mods\@NAME@.lua, mods\SkugMovesSystem.lua,
   mods\SkugUndizzyDisplay.lua, mods\SkugReverseDirections.lua,
   mods\SkugShadowRotation.lua, mods\SkugStarBar.lua,
   mods\@NAME@-state.txt and the mods\@NAME@ folder.
Do not delete the mod first: the changes would stay in the game.
If that happened, or the game was updated, close the game and delete
data02\characters-foits.gfs. SkullLoader makes a fresh one at the next
launch. This also removes other mods' changes to character files. Do the
same with data02\characters-win.gfs and data02\characters_jp-win.gfs for
Big Band's voice line.
Never delete anything in data01.

If the game does not start, install Microsoft's Visual C++ 2015-2022
Redistributable (x86).

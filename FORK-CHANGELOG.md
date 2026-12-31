# What this fork changes

A personal fork of [G502 Hub](https://github.com/Ahmedxsaad/g502-hub) by Ahmedxsaad. The branch `meins` holds the changes below on top of release 1.0.0. The branch `main` is the original, untouched.

The memory fixes are on offer to the original, and two bugs are reported there with their fixes. The rest isn't yet. The line under each heading says where that group stands there.

## Features

Upstream: named in [#41](https://github.com/Ahmedxsaad/g502-hub/issues/41), not offered yet.

- **On-screen popups:** DPI changes and profile changes each have their own switch (Settings).
- **Wait before switching back:** a slider on the Games & apps page sets how long an app's rule stays on after the app loses the focus, from none to 3 seconds. The original always waits 1 second.
- **Program picker for app rules:** the program is chosen from the installed ones, by its file, or by clicking its window. A rule can match more than one window name, because the same program's window can have different ones. A line under the field says whether such a window has been seen yet, and warns about names that many programs share, such as python3.
- The new texts are translated into all twelve languages.

## Memory

Upstream: offered in [#41](https://github.com/Ahmedxsaad/g502-hub/issues/41), which has the measurements. The first part, the file left open and the tray icon, is pull request [#42](https://github.com/Ahmedxsaad/g502-hub/pull/42). In a test setup, in the tray after the window was used maximised on a 4K screen, the original holds about 250 MB and this fork about 83 MB.

- Closed to the tray, the window gives back its buffers and its large pictures, and makes them again when it opens.
- After that, the freed memory is handed back to the system too (with glibc).
- A menu is freed when it closes.
- numpy and Qt's picture formats load only when something needs them, and Qt draws the color wheel.
- While the mouse is asleep or away, the tray icon is drawn again only when it has something new to say, not every second. The old icons filled a cache of 10 MB.
- Leaks closed: a few bytes for every row each time a list was filled again, and a file left open each time the mouse comes back (after about a thousand times the original can't open the mouse any more).
- The source text of imported modules is no longer kept in memory.

The price: opening the window from the tray takes about 50 ms longer when it is maximised on a 4K screen, because its buffers and pictures are made again. On a HERO, Proteus or G502 LIGHTSPEED the first opening after a start takes about 60 ms longer, because numpy loads then.

## Less work while idle

Upstream: not offered yet.

- The Games & apps page waits while it's out of sight, and a hidden window's page isn't filled again at every profile switch.
- The Button Spy sleeps until the mouse says something, instead of looking ten times a second.
- The look for running Steam games takes a third of the time it took, or less.
- Started without a mouse, the app looks for one every two seconds, not four times a second.

## Fixes

Upstream: the last two are reported with their fixes: dragging in [#43](https://github.com/Ahmedxsaad/g502-hub/issues/43) with pull request [#45](https://github.com/Ahmedxsaad/g502-hub/pull/45), the key recorder in pull request [#44](https://github.com/Ahmedxsaad/g502-hub/pull/44). The first two are named in [#41](https://github.com/Ahmedxsaad/g502-hub/issues/41), the rest not yet.

- After KWin restarts, the app sees the window in front again. While KWin is gone, an app's profile ends instead of staying on.
- A save doesn't replace a settings file that couldn't be read just then, which lost every rule and macro.
- "Allow access" on a mouse that was read already leaves it as it is, instead of reading it again off its computer profile.
- The first computer profile after each start of the app comes on two seconds sooner, and the window no longer stands still for that time. (Users in the `input` group never had this wait.)
- A button with an icon shortens its label to the room beside the icon.
- On a G502 X PLUS, a computer profile's lights are sent again half a second and four seconds after the app took the lights over, and a write the mouse refuses claims them once more. At some starts the lights of a profile that has them off stayed on until they were set by hand, and nothing sent them again. What the firmware does with the first write isn't known, so this is a likely cure, not a proven one. A refused write now leaves a line in the journal.
- A file dragged into a window whose rule switches the profile no longer drops on the way. The mouse lets go of a held button when it gets a new button mapping (seen on a G502 X PLUS), so the mapping now waits until the button is let go. What the buttons do still changes at once.
- Recording a key combination keeps its modifiers. The original stores Alt+Left as Left and Ctrl+W as W.

## Sleep, wake and start

Upstream: the DPI level and the app in front at the start are named in [#41](https://github.com/Ahmedxsaad/g502-hub/issues/41), the others not yet. None is offered yet.

- When the mouse wakes up or is plugged in again, its computer profile comes back on the DPI level it was on, not on the default one.
- An app in front at the start gets its computer profile on every mouse, not only a HERO.
- Connecting reads the mouse's profile directory once instead of twice, and a mouse that comes back isn't asked for its factory profiles again.
- A mouse that falls asleep just as a rule switches it to one of its own slots comes back on that slot, and your computer profile returns when the rule ends. In the original that profile stays off until the app is started again.
- A rule for the profile that is on anyway leaves its DPI level alone when it ends.
- **Change of behaviour:** when another program keeps taking the mouse, the app gives the computer profile up. The original then forgets it for good, also after a restart, until you pick it again. This fork tries it again when the mouse comes back or the app starts.

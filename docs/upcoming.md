# In the next update

These features are finished and run on the developer's own computer (Hyprland). **Their code is not in this repository yet**,
so `install.sh` does not give you them. The [guide](guide.md) describes what you get today. They were made and tried on
Hyprland only.

| Feature | In short |
| --- | --- |
| [Notepad](#notepad) | Drafts and notes that it edits over many requests and pastes where you say |
| [Going on with a task](#going-on-with-a-task) | "Continue" after a failure, a stop or a question, and small orders beside a running task |
| [Conversation memory](#conversation-memory) | It knows the last half hour of talk, also after a restart or with another model |
| [Waking it](#waking-it) | The name works in the middle of a sentence, and some requests work without it |
| [Only listen to me](#only-listen-to-me) | Other people's voices are removed |
| [Hiding the bar](#hiding-the-bar) | A small tab at the side of the screen |
| [Answers beside what they are about](#answers-beside-what-they-are-about) | Written answers keep out of the way |
| [Permission override](#permission-override) | No questions for one task |
| [Alexa: music and states](#alexa-music-and-states) | Music on a named Echo, and "which lights are on?" |
| [Phone](#phone) | Companion and independent mode, notepad, screen switch |

## Notepad

Say "draft a message to my landlord", "take notes" or "add that to my notes", and change it over as many requests as you
like ("make the second sentence shorter").

![The bar and the floating notepad with a message to a landlord, the changed day marked](media/notepad.png)

- You do not see the notepad, and Freefall knows that: it reads the new part to you. "Show me the notepad" opens a floating
  box that follows every edit and marks what changed. "Move it to the left", "hide it", or its X.
- "Paste it here" or "put it into the chat" pastes the whole note through the clipboard, which holds it afterwards. It asks
  wherever typing would ask, and sends nothing unless you say so.
- Each note is a text file in `~/.local/state/freefall/notepad`, readable by you only, until you have it deleted. All notes
  together hold 12,000 characters.
- Every request gives the model all notes, so they go to the provider you chose. Not with Qwen.

## Going on with a task

- Lights, music on an Echo, and the computer's volume and brightness change at once beside a running task, which does not
  notice. That also works while it waits for a yes or no: the question stays open. Other small errands go through the
  model, which then returns to the task.
- A task that failed, was stopped, met its limit of turns or asked you something is kept for half an hour. "Continue", "try
  again", "finish that", or your answer in any words goes on from there without repeating what worked. Other requests in
  between leave it alone.
- After a no to a question, going on asks again.
- Closing the bar or changing the model forgets the unfinished task.

## Conversation memory

Every request takes the conversation along: what you said, the answers, and the reports of agents, about half an hour of
talk. So you can give feedback in pieces and then say "pass that on".

- It outlasts a restart, another mode and another model, for a day, in `~/.local/state/freefall/conversation.json`, readable
  by you only and without long numbers. A model you switch to gets it too.
- Clear erases it, and so does switching screen sharing off or on.
- Qwen has no room for it and gets the last six messages, shortened.

This is separate from the [facts you ask it to remember](guide.md#teaching-it-your-system).

## Waking it

- The name wakes it at once, also in the middle of a sentence. Common misspellings of it by the speech recognition count
  too. No model is needed for that.
- After standby that began by itself, you can just ask, without the name. A decision model on the NPU judges the sentence
  first, on your computer. What it takes for a request goes to the chosen model for a second check, with the last exchange
  and what was heard in the last 5 minutes. Unless both are sure, nothing happens. Without that decision model only the
  name and other wake phrases work.
- After standby you asked for, you have to call it.
- It goes on standby at once when you probably talk to somebody else, not only after 20 seconds.
- Said a whole request before you noticed the standby? "Freefall, do what I just said."

What is heard on standby is kept in memory only, for 30 minutes at most, and Clear erases it. Besides the check above, the
last 5 minutes leave your computer only when a request points back to them, and older sentences only when the model asks for
them because you mean something it does not know. While muted nothing is kept.

## Only listen to me

Open the arrow in the bar, press **Record** under **My voice** and read the text aloud. From then on other voices are removed
before speech is recognised, all on your computer.

- The switch **Only listen to me** turns it off, **Forget** deletes the recording.
- Each microphone needs its own recording, the phone too.
- The recording is kept in `~/.config/freefall`, readable by you only.
- It is a convenience, not security: a recording of you could pass. It can also let others through or silence you now and
  then. It uses VoxLock (Apache-2.0) and a voice print.

## Hiding the bar

The arrow next to the X, or "hide the bar", leaves only a small tab at the side of the screen. It shows the state (a turning
arc: works, a dot: listens, two bars: standby, a ring: off, an exclamation mark: error), what is left of the usage, and how
many agents work. Rest the pointer on it for session and tokens.

![The tab while it works, listens, is on standby, is off, and after an error](media/tab.png)

Drag it along the edge or to the other side. Click it or say "show the bar" to get the bar back. A question brings the bar
back until it is answered.

## Answers beside what they are about

With screen sharing on, written text goes where it hides least. An answer about one thing on the screen stands beside that
thing. Or name a place: "tell me in the top left corner".

## Permission override

The open shield on the bar, and the same button in the phone app, stops all questions for permission. It is meant for a
harmless task that keeps asking. **It covers payments, sending, deleting, background commands and the agents, so mind what
runs.** If a question is open, pressing it answers yes.

- Only a real press turns it on. Freefall cannot do that itself.
- It goes off by the same button, when Freefall finds the task finished, and with every restart. The shield is yellow while
  it is on.
- What is refused without a question stays refused, such as buying through Alexa or commands that wreck the system.

## Alexa: music and states

- "Play Thriller by Michael Jackson on the kitchen Echo" starts on that Echo from Spotify, without a model. Use the name from
  the Alexa app; "my Echo Dot" is the one you chose at login. "Stop the music on the kitchen Echo" ends it.
- It works in a command you teach: "When I say party time, tell Alexa to play Thriller on the kitchen Echo."
- "Which lights are on?" or "is the hall lamp off?" reads the states from Alexa and changes nothing. Offline means that Alexa
  cannot reach the device, so its state is unknown. Temperatures, locks and sensors are not read.

## Phone

- **Companion mode**, in the menu, makes the phone a control pad while you sit at the computer: what Freefall says and does,
  its questions, the computer's microphone, voice, volume, brightness, music, workspaces, windows and screen, the notepad,
  the tasks, and what is left of both Codex and Claude. Microphone and voice stay at the computer, and the bar goes to the
  side until you leave.
- **Independent mode** has the same controls for use away from the computer: microphone and voice are on the phone, and the
  live view shows the desktop above the buttons.
- **Notepad**, in the menu, shows all notes and follows every edit. Not while the computer is locked.
- Tap **Screen on** or **Screen off** under the title to switch the computer's built-in screen.
- The microphone button goes on standby first. A tap on standby mutes, the next one listens again.

<img src="media/phone-companion.png" alt="The buttons of companion mode: light, desktop, sound, music, microphone" width="270">
<img src="media/phone-notepad.png" alt="The notepad on the phone with a shopping list" width="270">

## Smaller changes

- While the [laptop screen is off](guide.md#turning-the-laptop-screen-off-hyprland-only), the keyboard light of ASUS laptops
  is off too.

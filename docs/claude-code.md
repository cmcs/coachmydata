# Your coach in Claude Code

If you have a Claude subscription, you can talk to your coach from
[Claude Code](https://claude.com/claude-code) and use that subscription for the
conversation, instead of paying for each reply through the app's API key. The coach has
the same instructions and the same tools as the app's chat, so it can see and change
the same things: your goals, plan, food and strength log.

## Connect it

1. In the app, open **Settings → Claude Code** and choose **Create token**.
2. Copy the command it shows and run it in a terminal on the computer where you use
   Claude Code:

   ```bash
   claude mcp add --scope user --transport http coachmydata https://your-site/mcp --header "Authorization: Bearer cmd_..."
   ```

3. Start Claude Code and type `/mcp__coachmydata__coach`. That gives Claude the
   coach's instructions, then ask away.

The computer has to be able to reach your site. If the site is only on your home
network, so is this.

## What to know

- **Start with the coach command.** Without it Claude can still use the tools, but it
  has only a short summary of the coach's rules.
- **Claude Code asks before using a tool** until you allow it. The coach is also told to
  show you a change and wait for your yes, as in the app. To keep Claude Code's own
  question for changes, don't choose "always allow" for the tools that make them.
- **Some tools still use the app's API key**, because they call a model inside the app:
  building or rebuilding a plan, checking a new or changed goal, and the activity report.
  They show in Settings → AI usage. The conversation itself doesn't.
- **Plans take a few minutes.** If you stop Claude Code while one is being built, the app
  finishes it anyway.
- **Chats aren't shared.** The app doesn't see what you said in Claude Code, or the
  other way round. Changes to your plan, goals and logs show in both; reload the app
  to see them.

## The token

- It reaches your data only, and only through Claude Code's address (`/mcp`): it can't
  sign in to the app.
- It lasts until you remove or replace it in Settings. There's one per person, so a new
  one stops the old one working. Setting a new site password cancels it too.
- The app shows it once and keeps only a fingerprint of it. Claude Code keeps it in
  plain text in `~/.claude.json`, and your terminal may keep the command in its history.
  Treat it like a password.
- On a server without HTTPS, it crosses your network unencrypted, as your password does.

To disconnect, remove the token in Settings and run
`claude mcp remove --scope user coachmydata`.

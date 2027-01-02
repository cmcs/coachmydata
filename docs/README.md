# Docs

- **[design/](design/)**: how some features were designed and why. Code comments
  point here for the reasoning behind decisions.
  - [goal-feasibility.md](design/goal-feasibility.md): checking a new goal against
    the athlete's data before a plan is built
  - [activity-coaching-report.md](design/activity-coaching-report.md): the
    "Analyse this activity" report
  - [star-activities.md](design/star-activities.md): starring activities to keep
    them (now stored in app.db's `starred_activities`)
- **[claude-code.md](claude-code.md)**: using the coach from Claude Code, on your own
  Claude subscription
- **[google-sign-in.md](google-sign-in.md)**: setting up Google sign-in for your
  own server
- **[https.md](https.md)**: HTTPS certificates for your own server, for a public
  site or one only on your home network
- **[history/](history/)**: kept for the record, not current. The original build
  plan (for a Raspberry Pi on AWS Bedrock), the first coaching prompt draft, and
  an early bug list. The app has moved on from all three.

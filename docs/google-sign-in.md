# Google sign-in for your own server

Google sign-in is the recommended way to run CoachMyData, and you need it before
opening your server to the internet or sharing it. Until it's set up, the server
has one password for one athlete, which is only basic protection. You need your
own OAuth client from Google Cloud: it's free and takes about ten minutes. You
don't need this to try the app locally, because development uses the dev login
(see [CONTRIBUTING.md](../CONTRIBUTING.md#getting-set-up)).

Google only sends people back to an `https://` address with a real domain, so set
up HTTPS first: [https.md](https.md).

You'll need the address your site will have, e.g. `https://coach.example.com`
(the `SITE_DOMAIN` in `.env`).

## 1. Create a Google Cloud project

1. Go to <https://console.cloud.google.com/> and sign in with your Google account.
2. Open the project picker at the top and choose **New project**. Name it
   (e.g. "CoachMyData") and create it. Make sure it's selected afterwards.

## 2. Set up the consent screen

1. Go to **APIs & Services → OAuth consent screen** (shown as **Google Auth
   Platform** in newer consoles) and start the setup.
2. **App name**: CoachMyData (what people see when they sign in). **Support
   email**: your own.
3. **Audience**: **External**.
4. **Contact information**: your email. Agree to the policy and create.
5. Under **Data access** (or **Scopes**), you don't need to add anything: the
   app asks only for `openid`, `email` and `profile`, which are allowed by default.
6. Under **Audience**, leave the publishing status as **Testing** and add every
   person who should be able to sign in under **Test users**, yourself included.

**Two lists decide who can use your server**, because every account's coach
chats and plans are paid from your Claude API key:

- **Google's test users.** In Testing mode, Google lets through only the test
  users you list (up to 100).
- **The app's invites.** The first person to sign in on a new server becomes its
  admin. After that, the app creates an account only for an email an admin has
  invited in **Settings → Users**. People who already have an account need no
  invite.

So while the Google app is in Testing, a new person needs both: add them as a
test user here and invite them in the app. If you press **Publish app**, anyone
with a Google account gets past Google, and the app's invites are the only gate.

## 3. Create the OAuth client

1. Go to **APIs & Services → Credentials** (or **Clients**) → **Create
   credentials → OAuth client ID**.
2. **Application type**: Web application. **Name**: anything.
3. **Authorised JavaScript origins**: `https://coach.example.com`
4. **Authorised redirect URIs**: `https://coach.example.com/api/auth/callback/google`
   (your domain, exactly this path).
5. Create it. Copy the **Client ID** and **Client secret**.

## 4. Put them in `.env`

```
GOOGLE_CLIENT_ID=1234567890-abc...apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=GOCSPX-...
```

Restart the app (`docker compose up -d`). The login page now offers **Sign in
with Google**.

**Coming from the password?** It stops working and everyone is signed out. Sign in
with the Google address you gave when you chose the password, and you get the same
account with all its data. If you gave a different address, Google sign-in says you
haven't been invited: empty the two settings and restart to get the password back.

## If it doesn't work

- **`redirect_uri_mismatch`**: the redirect URI in step 3 must match the site's
  address exactly: `https`, the same domain, no trailing slash, the path
  `/api/auth/callback/google`. Changes can take a few minutes to apply.
- **"Access blocked: app has not completed the Google verification process"**:
  the account isn't in the test users list (step 2.6).
- **"This Google account hasn't been invited"** on the sign-in page: Google let
  them through, but they have no account and no invite. An admin invites them
  in Settings → Users.
- **The sign-in comes back to an `http://` address**: the app must be reached
  through Caddy (or another proxy that sets `X-Forwarded-Proto`), not on port
  5001 directly.

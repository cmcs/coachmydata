import './BasicSignInWarning.css';

export const GOOGLE_GUIDE_URL = 'https://github.com/cmcs/coachmydata/blob/main/docs/google-sign-in.md';

// On every page while the server signs in with one password instead of Google.
// Can't be dismissed: it goes away when Google sign-in is set up.
function BasicSignInWarning({ plainHttp }) {
  return (
    <div className="basic-sign-in-warning" role="note">
      <b>⚠️ This server isn't safe to open to the internet.</b>{' '}
      It's protected by one basic password{plainHttp && ', and without HTTPS passwords cross the network unencrypted'}.{' '}
      <a href={GOOGLE_GUIDE_URL} target="_blank" rel="noopener noreferrer">Set up Google sign-in</a>
    </div>
  );
}

export default BasicSignInWarning;

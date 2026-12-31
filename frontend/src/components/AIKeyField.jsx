// The two keys an admin can enter (backend ai_keys.py), in the setup step and in
// Settings → AI keys. The server never sends a saved key back.
export const AI_KEYS = {
  claude: {
    label: 'Claude API key',
    use: 'The coach, plans and activity reports. Paid by use from your own account.',
    url: 'https://console.anthropic.com/',
    site: 'console.anthropic.com',
  },
  gemini: {
    label: 'Gemini API key',
    use: 'The chat\'s Free mode and quick answers, on Google\'s free tier.',
    url: 'https://aistudio.google.com/',
    site: 'aistudio.google.com',
  },
};

function AIKeyField({ name, value, onChange, optional = false, disabled = false }) {
  const key = AI_KEYS[name];
  const id = `ai-key-${name}`;
  return (
    <div className="form-group">
      <label htmlFor={id}>{key.label}{optional && ' (optional)'}</label>
      {/* new-password: browsers would otherwise fill in the sign-in password */}
      <input id={id} type="password" value={value} onChange={e => onChange(e.target.value)}
             disabled={disabled} autoComplete="new-password" spellCheck={false} />
      <small className="form-help">
        {key.use} Get one at <a href={key.url} target="_blank" rel="noopener noreferrer">{key.site}</a>.
      </small>
    </div>
  );
}

export default AIKeyField;

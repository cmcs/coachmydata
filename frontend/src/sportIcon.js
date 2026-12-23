// Tab and home-screen icon for the athlete's primary sport: a runner or a
// rower. Until the dashboard knows the sport (or when signed out), index.html's
// neutral chart icon stays.
const ICONS = {
  running: { icon: '/favicon-running.svg', touch: '/apple-touch-icon-running.png' },
  rowing: { icon: '/favicon-rowing.svg', touch: '/apple-touch-icon-rowing.png' },
};

export function setSportIcon(sport) {
  const icons = ICONS[sport];
  if (!icons) return;
  document.querySelector('link[rel="icon"]')?.setAttribute('href', icons.icon);
  document.querySelector('link[rel="apple-touch-icon"]')?.setAttribute('href', icons.touch);
}

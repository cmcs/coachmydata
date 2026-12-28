import { marked } from 'marked';
import DOMPurify from 'dompurify';

marked.setOptions({
  breaks: true,
  gfm: true
});

// marked lets HTML in a reply through as it is, so DOMPurify cleans it. Nothing
// that loads from another site is kept either (an image, or a background set in
// a style): its address could carry the athlete's data out.
const CLEAN = {
  USE_PROFILES: { html: true },
  FORBID_TAGS: ['img', 'picture', 'source', 'video', 'audio', 'track', 'style'],
  FORBID_ATTR: ['src', 'srcset', 'poster', 'background', 'style']
};

/** A coach's reply (Markdown) as HTML that's safe to show */
export function renderReply(markdown) {
  return DOMPurify.sanitize(marked.parse(markdown), CLEAN);
}

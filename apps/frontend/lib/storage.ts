/**
 * Identity-namespaced localStorage (auth plan §6.5).
 *
 * Every per-account key is prefixed `rm:{uid}:` so two logged-in users on the
 * same browser never see each other's master resume, drafts, or column prefs.
 * Without an active identity (auth off, anonymous, or a non-app page) the raw
 * legacy key is used — byte-compatible with the pre-multi-user behaviour.
 *
 * `setActiveUid()` is called during render by `<UserKeyProvider>` at the top
 * of the `(default)` layout, so every page/component below it — including
 * their effects — already sees the right namespace. `migrateLegacyKeys()`
 * copies (then retires) the pre-multi-user raw keys once per uid, guarded by
 * a `rm_ls_migrated:{uid}` marker.
 */

const SCOPE_PREFIX = 'rm:';
const MIGRATED_MARKER_PREFIX = 'rm_ls_migrated:';

/** Keys every account had before namespacing — adopted verbatim on first use. */
const STATIC_KEYS = [
  'master_resume_id',
  'pending_job_description',
  'pending_scraped_job_id',
  'job_scraper_hidden_sources',
  'resume_matcher_content_language',
  'resume_matcher_ui_language',
  'resume_builder_draft',
  'resume_builder_settings',
  'resume_wizard_draft',
  'sidebar_nav_order',
  'companies.table.columns',
  'contacts.table.columns',
  'onboarding_completed',
  'onboarding_skipped',
  'onboarding_draft',
];

/** Id-suffixed keys — adopted by pattern, since ids can't be enumerated. */
const DYNAMIC_PREFIXES = [
  'company-email-draft:',
  'contact-email-draft:',
  'company_approval_dismissed_',
];

let activeUid: string | null = null;

export function setActiveUid(uid: string | null): void {
  activeUid = uid;
}

export function getActiveUid(): string | null {
  return activeUid;
}

function scopedKey(key: string): string {
  return activeUid === null ? key : `${SCOPE_PREFIX}${activeUid}:${key}`;
}

export function lsGet(key: string): string | null {
  if (typeof window === 'undefined') return null;
  return window.localStorage.getItem(scopedKey(key));
}

export function lsSet(key: string, value: string): void {
  if (typeof window === 'undefined') return;
  window.localStorage.setItem(scopedKey(key), value);
}

export function lsRemove(key: string): void {
  if (typeof window === 'undefined') return;
  window.localStorage.removeItem(scopedKey(key));
}

/**
 * One-time adoption of the pre-multi-user raw keys for this uid.
 *
 * Copies each candidate raw key into `rm:{uid}:…` when that slot is still
 * empty, then removes the raw key — the leftover data predates multi-user, so
 * only the first uid to log in should inherit it; a second account must start
 * clean rather than read the first account's leftovers. Idempotent per uid
 * via the `rm_ls_migrated:{uid}` marker (double-render safe).
 */
export function migrateLegacyKeys(uid: string | null): void {
  if (typeof window === 'undefined' || uid === null) return;
  const store = window.localStorage;
  const marker = `${MIGRATED_MARKER_PREFIX}${uid}`;
  if (store.getItem(marker) !== null) return;

  const adopt = (key: string): void => {
    const raw = store.getItem(key);
    if (raw !== null) {
      const scoped = `${SCOPE_PREFIX}${uid}:${key}`;
      if (store.getItem(scoped) === null) store.setItem(scoped, raw);
    }
    store.removeItem(key);
  };

  for (const key of STATIC_KEYS) adopt(key);

  // Collect before mutating — `removeItem` mid-enumeration shifts indices.
  const dynamic: string[] = [];
  for (let i = 0; i < store.length; i++) {
    const key = store.key(i);
    if (key === null) continue;
    if (key.startsWith(SCOPE_PREFIX) || key.startsWith(MIGRATED_MARKER_PREFIX)) continue;
    if (DYNAMIC_PREFIXES.some((prefix) => key.startsWith(prefix))) dynamic.push(key);
  }
  for (const key of dynamic) adopt(key);

  store.setItem(marker, 'true');
}

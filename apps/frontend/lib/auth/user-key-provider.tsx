'use client';

import { setActiveUid, migrateLegacyKeys } from '@/lib/storage';

/**
 * Activates the identity namespace for localStorage (auth plan §6.5).
 *
 * Mounted at the top of the `(default)` layout with the uid verified server-
 * side from the `rm_at` cookie. The module calls run **during render** (not
 * in an effect): children render after this body executes, and parent effects
 * would otherwise run *after* the children's effects — the first reads of
 * `master_resume_id` & co. must already be namespaced. Both calls are
 * idempotent, so StrictMode's double render is safe; the migration is additionally
 * marker-guarded per uid.
 */
export function UserKeyProvider({
  uid,
  children,
}: {
  uid: string | null;
  children: React.ReactNode;
}) {
  setActiveUid(uid);
  migrateLegacyKeys(uid);
  return <>{children}</>;
}

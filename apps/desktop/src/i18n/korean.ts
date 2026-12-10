/**
 * Korean is served as a backend language pack (`locales/ko.desktop.yaml`), not a bundled locale,
 * so the per-screen copy modules that key on `BundledLocale` would fall back to English. Each of
 * those modules keeps its Korean copy beside the bundled ones and picks it with this check.
 */
export function isKoreanLocale(locale: string): boolean {
  const id = locale.trim().toLowerCase().replace(/_/g, '-')

  return id === 'ko' || id.startsWith('ko-')
}

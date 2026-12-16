export function updateSearchParams(current, updates, { resetPage = false } = {}) {
  const next = new URLSearchParams(current);
  if (resetPage) next.delete('page');
  Object.entries(updates).forEach(([key, value]) => {
    if (value == null || value === '') next.delete(key);
    else next.set(key, String(value));
  });
  return next;
}

export function queryObject(searchParams, keys) {
  return keys.reduce((result, key) => {
    const value = searchParams.get(key);
    if (value) result[key] = value;
    return result;
  }, {});
}

export function positivePage(value) {
  const page = Number.parseInt(value, 10);
  return Number.isFinite(page) && page > 0 ? page : 1;
}

/* preferences saved under the old name (nix.*) carry over to orion.* once */
for (const key of Object.keys(localStorage)) {
  if (!key.startsWith('nix.') && !key.startsWith('nix-')) continue;
  const next = 'orion' + key.slice(3);
  if (localStorage.getItem(next) === null) localStorage.setItem(next, localStorage.getItem(key).replace(/nix-/g, 'orion-').replace(/Nix CLI/g, 'Orion CLI'));
}

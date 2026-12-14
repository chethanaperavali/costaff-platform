export default async function run(page, ui) {
  // Wait for hydration: sign-in button should be interactive
  await page.waitForSelector('form button', { timeout: 15000 });
  const snap = await ui.snapshot();

  // Find email/password fields and sign-in button
  const email = snap.match(/@(e\d+) textbox[^\n]*/g)?.join(' | ');
  const btn = snap.match(/@(e\d+) button "Sign in"/)?.[1];

  const filled = btn ? await ui.fill('@e3', 'test@example.com').catch(() => 'fill-fail') : 'no-btn';

  return { snap, email, btn, filled };
}

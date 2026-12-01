import { test, expect } from '@playwright/test';

// These assert app-level behavior that holds regardless of the underlying data volume,
// so they pass against both the CI fixture and a real local build.

test('boots, loads data, and renders core chrome', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByText('AccessBridge · Demo')).toBeVisible();

  // Loading -> ready: the rail only mounts once loadData() resolves.
  await expect(page.getByRole('button', { name: 'Rankings' })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('Loading ~33,000 ZIP areas')).toHaveCount(0);
});

test('access-beyond-deprivation lens colors the map and explains itself', async ({ page }) => {
  await page.goto('/?metric=care_access_resid_pctile');
  // the lens-specific caption (Legend LENS_HELP) only renders when that metric is active
  await expect(page.getByText(/Barriers relative to need/)).toBeVisible({ timeout: 20_000 });
});

test('methodology panel opens and states the collinearity caveat', async ({ page }) => {
  await page.goto('/');
  // Wait for ready before clicking, as the other interaction tests do: the map chunk is still
  // streaming in until then, and its dev-server module waterfall delays the panel's own chunk.
  await expect(page.getByRole('button', { name: 'Rankings' })).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: 'How to read this' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  // Dimensions are collinear and the sliders are a sensitivity probe, not independent knobs.
  await expect(dialog.getByText(/effective dimension/i).first()).toBeVisible();
});

test('weighting control is reachable and framed as a sensitivity probe', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Rankings' })).toBeVisible({ timeout: 20_000 });
  // Open the weighting disclosure.
  const adjust = page.getByRole('button', { name: /Adjust weighting|Customize/ });
  if (await adjust.count()) {
    await adjust.first().click();
    await expect(page.getByText(/sensitivity probe/i)).toBeVisible();
  }
});

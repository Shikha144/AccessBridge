import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { test, expect } from '@playwright/test';

const screenshotDir = resolve(process.cwd(), '../research_outputs/phase1_dashboard_screenshots');

test('research overview, insights, and map selection/comparison workflows', async ({ page }) => {
  mkdirSync(screenshotDir, { recursive: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('/?mode=ohio_research');

  await expect(page.getByRole('heading', { name: /Health and socioeconomic patterns across Lucas County/ })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('2020 Census ZCTAs', { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: resolve(screenshotDir, 'research-overview.png'), fullPage: true });

  await page.getByRole('button', { name: 'Research insights' }).click();
  await expect(page.getByRole('heading', { name: /Verified patterns, with their limits/ })).toBeVisible();
  await expect(page.getByText('ρ = 0.953')).toBeVisible();
  await page.screenshot({ path: resolve(screenshotDir, 'research-insights.png'), fullPage: true });

  await page.getByRole('button', { name: 'Explore map' }).click();
  const controls = page.getByRole('complementary', { name: 'Ohio research controls' });
  await expect(controls).toBeVisible();
  await page.getByRole('combobox', { name: 'Research indicator' }).selectOption('foodinsecu_pct');
  await expect(controls).toContainText('displayed separately from geographic food access');
  await page.getByLabel('Find an area by ZCTA').fill('43608');
  await page.getByRole('button', { name: 'Find', exact: true }).click();
  const details = page.getByRole('region', { name: 'Selected area details' });
  await expect(details.getByRole('heading', { name: /ZCTA 43608/ })).toBeVisible();
  await expect(details).toContainText('48.0%');
  await details.getByRole('button', { name: 'Compare area' }).click();
  await expect(details.getByRole('button', { name: 'Added to compare' })).toBeVisible();
  await page.getByLabel('Find an area by ZCTA').fill('43604');
  await page.getByRole('button', { name: 'Find', exact: true }).click();
  await expect(details.getByRole('heading', { name: /ZCTA 43604/ })).toBeVisible();
  await details.getByRole('button', { name: 'Compare area' }).click();
  const comparison = page.getByRole('region', { name: 'Area comparison' });
  await expect(comparison.getByRole('heading', { name: 'Compare areas (2/5)' })).toBeVisible();
  await expect(comparison.getByRole('columnheader', { name: /43608/ })).toBeVisible();
  await expect(comparison.getByRole('columnheader', { name: /43604/ })).toBeVisible();
  await expect(details.getByRole('button', { name: 'Added to compare' })).toBeVisible();
  await page.screenshot({ path: resolve(screenshotDir, 'research-map-selection.png'), fullPage: true });
  await comparison.scrollIntoViewIfNeeded();
  await page.screenshot({ path: resolve(screenshotDir, 'research-area-comparison.png'), fullPage: true });
});

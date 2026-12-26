import { test, expect } from '@playwright/test';

test.use({ baseURL: 'http://localhost:8088' });

test.describe('TPot.G auth and backend connectivity', () => {
  test('backend /api/auth/status responds with relogin_required field', async ({ page }) => {
    const res = await page.request.get('/api/auth/status');
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body).toHaveProperty('authenticated');
    expect(body).toHaveProperty('relogin_required');
  });

  test('page loads without backend disconnect overlay when backend is running', async ({ page }) => {
    await page.goto('/');
    await page.waitForTimeout(3000);
    await expect(page.locator('text=Backend Disconnected')).not.toBeVisible();
  });

  test('cinema tab shows login required message when not authenticated', async ({ page }) => {
    await page.goto('/');
    await page.waitForTimeout(3000);

    await page.keyboard.press('Alt+1');
    await page.waitForTimeout(2000);

    const loginMsg = page.getByText(/Telegram login required/);
    const authModal = page.getByRole('dialog');
    const hasLoginOrAuth = (await loginMsg.count() > 0) || (await authModal.count() > 0);
    expect(hasLoginOrAuth).toBeTruthy();
  });
});

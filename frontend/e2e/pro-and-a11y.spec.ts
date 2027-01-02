import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Auth Middleware, Pro Portfolio/KYC, Mobile Nav & Accessibility", () => {
  test("edge middleware redirects unauthenticated dashboard visits to /login", async ({ page }) => {
    await page.goto("/admin/dashboard");
    await expect(page).toHaveURL(/\/login\?next=%2Fadmin%2Fdashboard/);

    await page.goto("/customer/dashboard");
    await expect(page).toHaveURL(/\/login\?next=%2Fcustomer%2Fdashboard/);

    await page.goto("/settings");
    await expect(page).toHaveURL(/\/login\?next=%2Fsettings/);
  });

  test("professional draft project, empty publish rejection, upload+publish, and KYC verification", async ({
    page,
  }) => {
    const projectTitle = `E2E Draft Showcase ${Date.now()}`;

    await page.route("**/*", async (route) => {
      const req = route.request();
      if (req.method() === "PUT" && !req.url().includes("/api/v1")) {
        await route.fulfill({ status: 200, body: "" });
        return;
      }
      await route.continue();
    });

    await page.goto("/login");
    await page.getByPlaceholder("name@example.com").fill("contact@auraweddings.com");
    await page.getByPlaceholder("••••••••").fill("DevPass@2026!");
    await page.getByRole("button", { name: "Sign In to Account" }).click();
    await expect(page).toHaveURL(/\/professional\/dashboard/);

    await page.getByRole("button", { name: /Portfolio & Drafts/ }).click();
    await page.getByPlaceholder("New Project Title (starts as draft)").fill(projectTitle);
    await page.getByPlaceholder("Style (e.g. Candid)").fill("Editorial");
    await page.getByPlaceholder("Location").fill("Pune, Maharashtra");
    await page.getByRole("button", { name: "Create Draft Project" }).click();
    await expect(page.getByText("Draft project created! Upload a public photo before publishing.")).toBeVisible();

    const projectCard = page
      .locator("div")
      .filter({ hasText: projectTitle })
      .filter({ has: page.getByRole("button", { name: "Publish Project" }) })
      .last();
    await expect(projectCard).toBeVisible();

    // Empty publish must be blocked by backend validation
    await projectCard.getByRole("button", { name: "Publish Project" }).click();
    await expect(
      page.getByText(/at least one public media asset before publishing this project\./i).last()
    ).toBeVisible();

    // Select project for upload and upload a tiny valid PNG payload
    const uploadSelect = page.getByLabel("Target project for media upload");
    const targetValue = await uploadSelect
      .locator("option", { hasText: projectTitle })
      .first()
      .getAttribute("value");
    expect(targetValue).toBeTruthy();
    await uploadSelect.selectOption(targetValue!);

    const pngHeader = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64"
    );
    await page.locator('label:has-text("Upload Image") input[type="file"]').setInputFiles({
      name: "sample-portfolio.png",
      mimeType: "image/png",
      buffer: pngHeader,
    });
    await expect(page.getByText("Public asset uploaded & queued for sanitization.")).toBeVisible();

    // Unprocessed (pending) uploaded asset must still keep project blocked from publishing (BE2-1)
    await projectCard.getByRole("button", { name: "Publish Project" }).click();
    await expect(
      page.getByText(/at least one public media asset before publishing this project\./i).last()
    ).toBeVisible();

    // Seeded project with completed public media supports draft <-> published workflow
    const seededCard = page
      .locator("div")
      .filter({ hasText: "The Royal Maharashtrian Wedding of Aniket & Sneha" })
      .filter({ has: page.getByRole("button", { name: "Unpublish to Draft" }) })
      .last();
    await expect(seededCard).toBeVisible();
    await seededCard.getByRole("button", { name: "Unpublish to Draft" }).click();
    await expect(page.getByText("Project status set to 'draft'.").last()).toBeVisible();
    const unpublishedSeeded = page
      .locator("div")
      .filter({ hasText: "The Royal Maharashtrian Wedding of Aniket & Sneha" })
      .filter({ has: page.getByRole("button", { name: "Publish Project" }) })
      .last();
    await unpublishedSeeded.getByRole("button", { name: "Publish Project" }).click();
    await expect(page.getByText("Project status set to 'published'.").last()).toBeVisible();

    // KYC verification submission under private key
    await page.getByRole("button", { name: /KYC Verification/ }).click();
    await page.getByPlaceholder("Verification notes / GSTIN").fill("GSTIN-27AADCA1234F1Z5");
    await page.locator('label:has-text("Upload Document & Submit") input[type="file"]').setInputFiles({
      name: "studio-kyc.png",
      mimeType: "image/png",
      buffer: pngHeader,
    });
    await expect(page.getByText("Verification document submitted securely to admin queue.")).toBeVisible();

    // Availability calendar: block & unblock a date cleanly
    await page.getByRole("button", { name: /^Availability \(/ }).click();
    await page.getByLabel("Block Shoot Date").fill("2027-06-15");
    await page.getByLabel("Reason (optional)").fill("E2E equipment maintenance");
    await page.getByRole("button", { name: "Block Date" }).click();
    await expect(page.getByText("2027-06-15")).toBeVisible();
    await page.getByRole("button", { name: "Unblock" }).first().click();
    await expect(page.getByText("Blocked date removed.")).toBeVisible();

    // Studio Profile & Catalog + Messages tabs load cleanly
    await page.getByRole("button", { name: "Profile & Catalog" }).click();
    await expect(page.getByRole("heading", { name: /Edit Studio Profile/ })).toBeVisible();
    await page.getByRole("button", { name: "Messages" }).click();
  });

  test("email verification route handles invalid token cleanly and admin operations/users tabs load", async ({
    page,
  }) => {
    await page.goto("/verify-email?token=invalid-demo-token-123");
    await expect(page.getByRole("heading", { name: "Verify Email Address" })).toBeVisible();
    await expect(page.getByText(/invalid or has expired/i)).toBeVisible();

    await page.goto("/login");
    await page.getByPlaceholder("name@example.com").fill("admin@maancamera.com");
    await page.getByPlaceholder("••••••••").fill("DevAdmin@2026!");
    await page.getByRole("button", { name: "Sign In to Account" }).click();
    await expect(page).toHaveURL(/\/admin\/dashboard/);

    await page.getByRole("button", { name: /Bookings, Disputes/ }).click();
    await expect(page.getByLabel("Filter platform bookings by status")).toBeVisible();

    await page.getByRole("button", { name: /Users \(/ }).click();
    await expect(page.getByLabel("Filter users by role")).toBeVisible();
  });

  test("mobile responsive menu toggle and zero critical/serious Axe accessibility violations", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/");
    const toggle = page.getByRole("button", { name: "Toggle mobile menu" });
    await expect(toggle).toBeVisible();
    await toggle.click();
    await expect(page.getByRole("link", { name: "Explore Professionals" })).toBeVisible();
    await page.getByRole("link", { name: "Explore Professionals" }).click();
    await expect(page).toHaveURL(/\/search/);

    await page.setViewportSize({ width: 1280, height: 800 });
    const routes = ["/", "/search", "/login", "/compare", "/professionals/aura-weddings"];
    for (const route of routes) {
      await page.goto(route);
      await page.waitForLoadState("networkidle");
      const results = await new AxeBuilder({ page }).analyze();
      const blocking = results.violations.filter(
        (violation) => violation.impact === "critical" || violation.impact === "serious"
      );
      expect(
        blocking,
        `Accessibility violations on ${route}: ${JSON.stringify(blocking, null, 2)}`
      ).toEqual([]);
    }
  });
});

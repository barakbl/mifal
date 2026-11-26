import { expect, test } from '@playwright/test'
import { wp } from './helpers'

// The shared whiteboard in the New ticket dialog (fake agents): draw, undo, send, and the planner draws back.
test('whiteboard: draw, undo, and the planner adds shapes', async ({ page }) => {
  await page.goto(wp())
  await page.getByTestId('board-new-ticket').click()
  await page.getByTestId('ticket-board-toggle').click()
  const board = page.getByTestId('whiteboard')
  await expect(board).toBeVisible({ timeout: 30_000 })
  const canvas = board.locator('canvas.interactive')
  await expect(canvas).toBeVisible()

  // pen tool (key 7 = freedraw), then one stroke
  await canvas.click({ position: { x: 5, y: 5 } }) // focus
  await page.keyboard.press('7')
  const box = (await canvas.boundingBox())!
  await page.mouse.move(box.x + 150, box.y + 150)
  await page.mouse.down()
  await page.mouse.move(box.x + 220, box.y + 190, { steps: 8 })
  await page.mouse.up()
  await expect(board).toHaveAttribute('data-count', '1')

  await page.keyboard.press('ControlOrMeta+z')
  await expect(board).toHaveAttribute('data-count', '0')
  await page.keyboard.press('ControlOrMeta+Shift+z')
  await expect(board).toHaveAttribute('data-count', '1')

  const chatTab = page.getByRole('tab', { name: 'Planner chat' })
  if (await chatTab.isVisible()) await chatTab.click() // below lg one pane shows at a time
  await page.getByTestId('ticket-chat-input').fill('Please sketch a flow')
  await page.keyboard.press('Enter')
  await expect(page.getByTestId('ticket-chat-drew')).toBeVisible({ timeout: 30_000 })
  // 1 stroke + a rectangle with its label, an ellipse with its label, and an arrow
  await expect(board).not.toHaveAttribute('data-count', '1')
})

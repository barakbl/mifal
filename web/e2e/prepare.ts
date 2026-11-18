// Run by the playwright webServer command *before* the server starts (Playwright may start the web server
// before globalSetup, so the project is prepared here instead). See global-setup.ts for what it creates.
import globalSetup from './global-setup.ts'

await globalSetup()

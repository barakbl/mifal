import '@testing-library/jest-dom/vitest'
import { configure } from '@testing-library/react'

// Under CPU load (the server suite or other runs on the same machine) `findBy*`/`waitFor` can miss their 1 s default
// before React has rendered. A passing test never waits the full time.
configure({ asyncUtilTimeout: 5000 })

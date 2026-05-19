/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext } from 'react'

const BatchStatusContext = createContext({
  open: false,
  setOpen: () => {},
  summary: null,
  setSummary: () => {},
})

export function BatchStatusProvider({ value, children }) {
  return <BatchStatusContext.Provider value={value}>{children}</BatchStatusContext.Provider>
}

export function useBatchStatus() {
  return useContext(BatchStatusContext)
}

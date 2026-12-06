import { createContext, useContext } from "react";

/** Components dispatch command strings; the shell (#117) provides the real dispatcher. */
export type Dispatch = (command: string) => void;

export const CommandContext = createContext<Dispatch>(() => undefined);

export function useDispatch(): Dispatch {
  return useContext(CommandContext);
}

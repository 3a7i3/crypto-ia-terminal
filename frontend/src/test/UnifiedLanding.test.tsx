import {it,expect,vi,afterEach} from 'vitest';
import {render,screen,cleanup} from '@testing-library/react';
import App from '../App';
afterEach(()=>{cleanup();vi.unstubAllGlobals();});
for(const path of ['/','/direction'])it('opens Marché from '+path,async()=>{
 vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new Error('offline test')));
 window.history.replaceState({},'',path);
 render(<App/>);
 expect(await screen.findByTestId('scanner-radar')).toBeTruthy();
 // 2026-12-26 (décision Mathieu) : l'Accueil est supprimé ; l'application s'ouvre sur Marché.
 // An unreadable source stays visible, never an empty machine.
 expect(window.location.pathname).toBe('/paper-live/market');
 expect(await screen.findByText('Machine : état incomplet')).toBeTruthy();
});

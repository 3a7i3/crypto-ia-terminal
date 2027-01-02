import {it,expect,vi,afterEach} from 'vitest';
import {render,screen,cleanup} from '@testing-library/react';
import App from '../App';
afterEach(()=>{cleanup();vi.unstubAllGlobals();});
for(const path of ['/paper-live/market','/direction'])it('opens Marché from '+path,async()=>{
 vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new Error('offline test')));
 window.history.replaceState({},'',path);
 render(<App/>);
 expect(await screen.findByTestId('scanner-radar')).toBeTruthy();
 // An unreadable source stays visible, never an empty machine.
 expect(window.location.pathname).toBe('/paper-live/market');
 expect(await screen.findByText('Machine : état incomplet')).toBeTruthy();
});
it('opens the register without fabricating progress when offline', async()=>{
 vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new Error('offline test')));
 window.history.replaceState({},'','/');
 render(<App/>);
 expect(await screen.findByTestId('trial-register')).toBeTruthy();
 expect(window.location.pathname).toBe('/accueil');
 expect(await screen.findByText(/Réseau indisponible.*Aucun état connu/)).toBeTruthy();
 expect(screen.queryByText('En cours')).toBeNull();
 expect(screen.queryByText('Réussi')).toBeNull();
});

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('verbaTrailSpeech', {
  status: () => ipcRenderer.invoke('speaking:status'),
  transcribe: audio => ipcRenderer.invoke('speaking:transcribe', audio),
});

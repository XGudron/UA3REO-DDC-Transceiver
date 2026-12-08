"""Pure Windows device-selection tests on a host without Windows drivers."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'windows'))
from windows_audio import family, resolve_windows, GUID

def dev(name,api,i,o):return dict(name=name,hostapi=api,max_input_channels=i,max_output_channels=o,default_samplerate=48000)
inv=[dev('Speakers (Realtek)',0,0,2),dev('Microphone (Realtek)',0,1,0),dev('Speakers (Realtek)',1,0,2),dev('Microphone (Realtek)',1,1,0),dev('Headphones (MI AIRDOTS BASIC_R Stereo)',1,0,2),dev('Headset (MI AIRDOTS BASIC_R Hands-Free AG Audio)',1,1,0),dev('Headset (Other Bluetooth Hands-Free AG Audio)',1,1,0),dev('Headphones (USB Studio)',1,0,2),dev('Microphone (USB Studio)',1,1,0)]
api=[dict(name='MME',default_output_device=0,default_input_device=1),dict(name='Windows WASAPI',default_output_device=4,default_input_device=3)]
assert resolve_windows(inv,api,(1,0),('',''))[:4]==(5,4,True,True)
assert resolve_windows(inv,api,(1,0),('@system',''))[:2]==(3,4)
assert resolve_windows(inv,api,(1,0),('@disabled',''))[:2]==(-2,4)
assert resolve_windows(inv,api,(1,0),('Microphone (Realtek)','Speakers (Realtek)'))[:2]==(3,2)
assert resolve_windows(inv,api,(1,0),('','Headphones (USB Studio)'))[:2]==(8,7)
assert resolve_windows(inv,api,(1,0),('Missing input','Missing output'))[:2]==(-2,4)
api[1]['default_output_device']=2
assert resolve_windows(inv,api,(1,0),('',''))[:2]==(3,2)
assert family('Наушники (MI AIRDOTS BASIC_R Stereo)')==family('Headset (MI AIRDOTS BASIC_R Hands-Free AG Audio)')
assert bytes(GUID.parse('BCDE0395-E52F-467C-8E3D-C4579291692E')).hex()=='9503debc2fe57c468e3dc4579291692e'
print('PASS: WASAPI priority, paired Bluetooth and USB microphone, unrelated input isolation, explicit and disabled input, missing device, default return, COM GUID layout')

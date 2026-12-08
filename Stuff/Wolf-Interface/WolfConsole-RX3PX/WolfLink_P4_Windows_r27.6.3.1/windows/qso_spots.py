"""Pure spot-to-call labelling. No transmitter identity inferred from a DX spot."""
import re
from worked import band_of

ORDER={"WOLF":0,"DX SUMMIT":1,"DX":2,"RBN":3,"PSKREPORTER":4,"SHORT-WAVE":5,"DXSPIDER":6,"HAMQTH":7}
def spot_index(spots,hz):
    band=band_of(hz)
    if not band:return {}
    index={}
    for spot in spots:
        call=str(spot.get('call','')).strip().upper()
        if not re.fullmatch(r'[A-Z0-9][A-Z0-9/-]{1,23}',call):continue
        try:other=band_of(int(spot.get('hz',0)))
        except (ValueError,TypeError):continue
        if other!=band:continue
        source=str(spot.get('source','')).strip().upper()
        if source not in ORDER:continue
        label=source
        if source=='WOLF':
            model=str(spot.get('detail','')).strip().upper()
            if re.fullmatch(r'WOLF(?:[ -][A-Z0-9.]{1,12}|[0-9]{1,2})?',model):label=re.sub(r'^WOLF[- ]?(?=\d)', 'WOLF ', model)
            elif re.fullmatch(r'[0-9]{1,2}(?:\.[0-9]{1,2})?',model):label='WOLF '+model
        labels=index.setdefault(call,{})
        # Prefer specific WOLF model over a generic WOLF label.
        if source not in labels or (source=='WOLF' and labels[source]=='WOLF'):labels[source]=label
    return {call:[labels[k] for k in sorted(labels,key=ORDER.get)] for call,labels in index.items()}

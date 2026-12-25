// Optional engine knobs. To enable scene controls declare "transport" in the
// scene and define SOMA_TRANSPORT_CONTROLS before including the engine library.
#ifndef SY_CONTROLS_INCLUDED
#define SY_CONTROLS_INCLUDED
#ifdef SOMA_TRANSPORT_CONTROLS
cbuffer SyControls:register(b1){
    float syScatterGain,syContactGain,syBounceGain,syOpticsGain;
};
#else
static const float syScatterGain=1.,syContactGain=1.,syBounceGain=1.,syOpticsGain=1.;
#endif
#endif

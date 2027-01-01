// One renderer, two command surfaces. Keep the original player available to both.
#include "../Player/player.cpp"
#ifdef SOMA_AGENT
#include "agent.cpp"
#else
#include "transport.cpp"
#endif

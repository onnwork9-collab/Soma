// Studio camera controls. The View cbuffer has five spare float4 values.
// spare[2] starts at float 28 in the 48-float track. spare[3] starts at 32.
// A zero packet preserves the original projection and lighting.
#ifndef SOMA_STUDIO_DIRECTION
#define SOMA_STUDIO_DIRECTION

// Image fractions to clip space. Positive Y in the control moves downward.
float2 syPan(){
    return float2(2., -2.) * spare[2].xy;
}

float3 syGrade(float3 light){
    float exposure=spare[2].z, warmth=spare[2].w;
    return light * exp2(exposure + warmth * float3(.44, 0., -.44));
}

float syKey(){return max(0., 1. + spare[3].x);}
float syFill(){return max(0., 1. + spare[3].y);}

// Apply the same horizontal rotation to the light and its shadow camera.
float2 syRotateSlope(float2 v){
    float s, c;
    sincos(radians(spare[3].z),s,c);
    return float2(c*v.x+s*v.y, -s*v.x+c*v.y);
}
#endif

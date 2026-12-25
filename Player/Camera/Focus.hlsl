// Off-axis thin lens with a tilted convergence plane z + dot(tilt,xy) = D.
// Coordinates are in the central camera frame. Lens offsets are in metres.
#ifndef SOMA_FOCUS
#define SOMA_FOCUS
float2 syLensRay(float2 slope,float2 aperture,float D,float2 tilt) {
    return slope-aperture*((1.+dot(tilt,slope))/D);
}
// xy is relative to the sampled lens origin. Keep homogeneous projection
// linear so normal perspective interpolation and near clipping still work.
float2 syLensProject(float2 xy,float z,float2 aperture,float D,float2 tilt) {
    return xy+aperture*((z+dot(tilt,xy))/max(.0001,D-dot(tilt,aperture)));
}
#endif

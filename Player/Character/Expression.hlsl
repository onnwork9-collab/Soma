// Soma 2.2. Normalized expression values from the native shutter sample.
// Each pair is ordered from negative X to positive X in local head space.
#ifndef SY_EXPRESSION
#define SY_EXPRESSION
cbuffer SyExpression : register(b2){
    float2 syInnerBrow,syOuterBrow;
    float2 syLid,syCheek;
    float2 syCorner,sySneer;
    float syJaw,syPurse,syPress,syChin;
};
float sySide(float2 action,float x,float blendRadius){
    return lerp(action.x,action.y,smoothstep(-blendRadius,blendRadius,x));
}
float syMean(float2 action){return dot(float2(.5,.5),action);}
#endif

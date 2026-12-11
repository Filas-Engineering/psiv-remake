// The television look: a picture line is a beam whose width follows how bright it is, the picture is softened
// sideways by a signal's bandwidth, and a stripe mask sits on top, all in linear light. Drawn through SpriteBatch with the
// frame as the texture, stretched over the destination rectangle (see Display.cs). Compile with
//   ShadowDuskCLI Crt.fx Crt.mgfx /Profile:OpenGL
// and keep Crt.mgfx beside it: it is embedded in the sample.

#if OPENGL
	#define PS_MODEL ps_3_0
#else
	#define PS_MODEL ps_4_0
#endif

sampler2D TextureSampler : register(s0);

// The frame's size in pixels, then the destination's.
float4 Sizes;
// x: strength 0..1, y: curvature 0..1, z: mask 0..1, w: corner shade 0..1
float4 Look;

struct VertexShaderOutput
{
	float4 Position : SV_POSITION;
	float4 Color : COLOR0;
	float2 TextureCoordinates : TEXCOORD0;
};

float3 Fetch(float2 cell)
{
	float2 uv = (clamp(cell, float2(0, 0), Sizes.xy - 1) + 0.5) / Sizes.xy;
	return pow(max(tex2D(TextureSampler, uv).rgb, 0.0), 2.2);
}

float4 MainPS(VertexShaderOutput input) : COLOR0
{
	float amount = Look.x;
	float2 uv = input.TextureCoordinates;

	// A gentle barrel curve, off at zero.
	float2 c = uv * 2.0 - 1.0;
	float curve = Look.y * 0.06;
	c *= 1.0 + curve * dot(c, c);
	c /= 1.0 + curve * 2.0;
	float2 warped = c * 0.5 + 0.5;
	float inside = step(0.0, warped.x) * step(warped.x, 1.0) * step(0.0, warped.y) * step(warped.y, 1.0);

	float2 pos = warped * Sizes.xy;
	float2 cell = floor(pos);
	float2 f = pos - cell - 0.5;

	// The signal's softness sideways: a short gaussian over the neighbouring pixels.
	float sigma = 0.30 + 0.28 * amount;
	float3 sum = 0;
	float weights = 0;
	[unroll]
	for (int i = -2; i <= 2; i++)
	{
		float d = i - f.x;
		float w = exp(-d * d / (2.0 * sigma * sigma));
		sum += w * Fetch(cell + float2(i, 0));
		weights += w;
	}
	float3 color = sum / weights;

	// The beam: wider for a bright line, thin for a dark one, so bright areas fill their lines.
	float luma = dot(color, float3(0.299, 0.587, 0.114));
	float beam = lerp(0.20, 0.42, saturate(luma));
	float beamLine = exp(-f.y * f.y / (2.0 * beam * beam));
	float scale = Sizes.w / Sizes.y;
	float visible = saturate((scale - 1.5) / 2.0);
	color *= lerp(1.0, beamLine * 1.18, amount * visible * 0.9);

	// A stripe of red, green and blue a window pixel wide, once the picture is big enough to carry it.
	float stripe = fmod(floor(input.TextureCoordinates.x * Sizes.z), 3.0);
	float3 mask = stripe < 0.5 ? float3(1.0, 0.0, 0.0) : stripe < 1.5 ? float3(0.0, 1.0, 0.0) : float3(0.0, 0.0, 1.0);
	float maskAmount = Look.z * amount * saturate((Sizes.z / Sizes.x - 2.0) / 2.0);
	color *= lerp(1.0, 0.6 + 1.2 * mask * 0.6, maskAmount * 0.55);

	// The corners fall off a little.
	float2 e = abs(uv * 2.0 - 1.0);
	float shade = 1.0 - Look.w * amount * 0.35 * pow(max(e.x, e.y), 4.0);
	color *= shade;

	color = pow(saturate(color), 1.0 / 2.2);
	return float4(color * inside, 1.0) * input.Color;
}

technique Crt
{
	pass P0
	{
		PixelShader = compile PS_MODEL MainPS();
	}
}

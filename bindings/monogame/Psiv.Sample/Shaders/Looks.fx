// The window's picture looks as pixel shaders, one technique each, drawn through SpriteBatch with the frame as the texture,
// stretched over the destination rectangle (see Display.cs):
//   Tv       a television: a scan line a picture line whose beam widens with its brightness, the picture softened sideways by
//            a signal's bandwidth, a stripe mask, a glow round bright areas and a corner shade; a slight barrel curve and
//            rounded corners where Look.y is above zero (Curved TV)
//   Monitor  a studio monitor: a sharp signal, thin lines, a fine grille, a strong glow, no curve
//   Console  a console on a television through a composite cable: the luma keeps its detail, the colour bleeds sideways
//            (so the checkerboard dither of the original's art blends into its in-between colours), over light scan lines
//   Lcd      a handheld's screen: a dark gap between pixels and a red, green and blue stripe inside each, over a lifted black
// Compile with
//   DOTNET_ROOT=$HOME/.dotnet DOTNET_ROLL_FORWARD=Major ShadowDuskCLI Looks.fx Looks.mgfx /Profile:OpenGL
// and keep Looks.mgfx beside it: it is embedded in the sample.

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

float3 Raw(float2 cell)
{
	float2 uv = (clamp(cell, float2(0, 0), Sizes.xy - 1) + 0.5) / Sizes.xy;
	return tex2D(TextureSampler, uv).rgb;
}

float3 Lin(float3 c)
{
	return pow(max(c, 0.0), 2.2);
}

float3 Gam(float3 c)
{
	return pow(saturate(c), 1.0 / 2.2);
}

float Luma(float3 c)
{
	return dot(c, float3(0.299, 0.587, 0.114));
}

// How much of the destination's rectangle covers this point: a box with rounded corners (`radius` window pixels) whose
// edge is one window pixel wide, so the curve's edge is not jagged.
float Cover(float2 warped, float radius)
{
	float2 p = (warped - 0.5) * Sizes.zw;
	float2 q = abs(p) - (Sizes.zw * 0.5 - radius);
	float dist = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - radius;
	return saturate(0.5 - dist);
}

// A line of the frame, softened sideways by a gaussian over the neighbouring pixels, in linear light.
float3 Row(float2 cell, float x, float sigma)
{
	float3 sum = 0;
	float weights = 0;
	[unroll]
	for (int i = -2; i <= 2; i++)
	{
		float d = i - x;
		float w = exp(-d * d / (2.0 * sigma * sigma));
		sum += w * Lin(Raw(cell + float2(i, 0)));
		weights += w;
	}
	return sum / weights;
}

// What a bright pixel at `o` frame pixels from here adds to the glow round it.
float3 Glow(float2 cell, float2 o)
{
	return max(Lin(Raw(floor(cell + o + 0.5))) - 0.35, 0.0);
}

float3 Halo(float2 cell, float r)
{
	float s = r * 0.7071;
	float3 sum = Glow(cell, float2(r, 0)) + Glow(cell, float2(-r, 0)) + Glow(cell, float2(0, r)) + Glow(cell, float2(0, -r));
	sum += Glow(cell, float2(s, s)) + Glow(cell, float2(-s, s)) + Glow(cell, float2(s, -s)) + Glow(cell, float2(-s, -s));
	return sum * 0.125;
}

float Beam(float luma, float low, float high)
{
	return lerp(low, high, saturate(luma));
}

float Line(float d, float beam)
{
	return exp(-d * d / (2.0 * beam * beam));
}

// The tube: the television and the monitor differ only in these numbers.
float3 Tube(float2 uv, float curve, float soft, float softMore, float beamLow, float beamHigh, float gain, float grille, float glow, float shadeAmount, out float cover)
{
	float amount = Look.x;

	float2 c = uv * 2.0 - 1.0;
	float k = curve * 0.06;
	c *= 1.0 + k * dot(c, c);
	c /= 1.0 + k * 2.0;
	float2 warped = c * 0.5 + 0.5;
	cover = Cover(warped, curve * 0.04 * min(Sizes.z, Sizes.w));

	float2 pos = warped * Sizes.xy;
	float2 cell = floor(pos);
	float2 f = pos - cell - 0.5;

	float sigma = soft + softMore * amount;
	float3 r0 = Row(cell, f.x, sigma);
	float3 rm = Row(cell + float2(0, -1), f.x, sigma);
	float3 rp = Row(cell + float2(0, 1), f.x, sigma);

	// Each line is a beam whose width follows how bright the line is, so bright areas fill their lines and dark ones
	// leave a gap; the neighbours' beams reach in when the line is wide.
	float scale = Sizes.w / Sizes.y;
	float visible = saturate((scale - 1.5) / 2.0);
	float3 scan = r0 * Line(f.y, Beam(Luma(r0), beamLow, beamHigh))
		+ rm * Line(f.y + 1.0, Beam(Luma(rm), beamLow, beamHigh))
		+ rp * Line(f.y - 1.0, Beam(Luma(rp), beamLow, beamHigh));
	float3 color = lerp(r0, scan * gain, amount * visible * 0.9);

	// The glow round bright areas, light scattered in the glass.
	color += Halo(cell, 2.5) * glow * amount;

	// A stripe of red, green and blue a window pixel wide, once the picture is big enough to carry it.
	float stripe = fmod(floor(uv.x * Sizes.z), 3.0);
	float3 mask = stripe < 0.5 ? float3(1.0, 0.0, 0.0) : stripe < 1.5 ? float3(0.0, 1.0, 0.0) : float3(0.0, 0.0, 1.0);
	float maskAmount = Look.z * amount * grille * saturate((scale - 3.0) / 3.0);
	color *= lerp(1.0, (0.6 + 0.72 * mask) * 1.12, maskAmount * 0.55);

	// The corners fall off.
	float2 e = abs(uv * 2.0 - 1.0);
	color *= 1.0 - shadeAmount * amount * 0.35 * pow(max(e.x, e.y), 4.0);
	return color;
}

float4 TvPS(VertexShaderOutput input) : COLOR0
{
	float cover;
	float3 color = Tube(input.TextureCoordinates, Look.y, 0.22, 0.16, 0.16, 0.38, 1.14, 1.0, 0.22, Look.w, cover);
	return float4(Gam(color) * cover, 1.0) * input.Color;
}

float4 MonitorPS(VertexShaderOutput input) : COLOR0
{
	float cover;
	float3 color = Tube(input.TextureCoordinates, 0.0, 0.17, 0.08, 0.18, 0.34, 1.1, 0.5, 0.34, 0.15, cover);
	return float4(Gam(color) * cover, 1.0) * input.Color;
}

// Luma at full detail, colour smeared over seven pixels: what a composite cable carries.
float3 Composite(float2 cell, float x, float lumaSigma, float chromaSigma)
{
	float y = 0, i = 0, q = 0, wy = 0, wc = 0;
	[unroll]
	for (int n = -3; n <= 3; n++)
	{
		float d = n - x;
		float3 s = Raw(cell + float2(n, 0));
		float a = exp(-d * d / (2.0 * lumaSigma * lumaSigma));
		float b = exp(-d * d / (2.0 * chromaSigma * chromaSigma));
		y += a * Luma(s);
		i += b * dot(s, float3(0.596, -0.274, -0.322));
		q += b * dot(s, float3(0.211, -0.523, 0.312));
		wy += a;
		wc += b;
	}
	y /= wy;
	i /= wc;
	q /= wc;
	return Lin(float3(y + 0.956 * i + 0.621 * q, y - 0.272 * i - 0.647 * q, y - 1.106 * i + 1.703 * q));
}

float4 ConsolePS(VertexShaderOutput input) : COLOR0
{
	float amount = Look.x;
	float2 uv = input.TextureCoordinates;
	float2 pos = uv * Sizes.xy;
	float2 cell = floor(pos);
	float2 f = pos - cell - 0.5;

	float lumaSigma = 0.27 + 0.13 * amount;
	float chromaSigma = 0.50 + 0.90 * amount;
	float3 r0 = Composite(cell, f.x, lumaSigma, chromaSigma);
	float3 rm = Composite(cell + float2(0, -1), f.x, lumaSigma, chromaSigma);
	float3 rp = Composite(cell + float2(0, 1), f.x, lumaSigma, chromaSigma);

	float scale = Sizes.w / Sizes.y;
	float visible = saturate((scale - 1.5) / 2.0);
	float3 scan = r0 * Line(f.y, Beam(Luma(r0), 0.30, 0.46))
		+ rm * Line(f.y + 1.0, Beam(Luma(rm), 0.30, 0.46))
		+ rp * Line(f.y - 1.0, Beam(Luma(rp), 0.30, 0.46));
	float3 color = lerp(r0, scan * 1.08, amount * visible * 0.75);

	float2 e = abs(uv * 2.0 - 1.0);
	color *= 1.0 - Look.w * amount * 0.2 * pow(max(e.x, e.y), 4.0);
	return float4(Gam(color) * Cover(uv, 0.0), 1.0) * input.Color;
}

float4 LcdPS(VertexShaderOutput input) : COLOR0
{
	float amount = Look.x;
	float2 uv = input.TextureCoordinates;
	float2 pos = uv * Sizes.xy;
	float2 cell = floor(pos);
	float2 f = pos - cell;
	float3 color = Raw(cell);

	// A dark gap between pixels, as wide as a window pixel or so, once a picture pixel is a few window pixels across.
	float scale = Sizes.w / Sizes.y;
	float gap = clamp(1.3 / scale, 0.06, 0.16);
	float edge = min(min(f.x, 1.0 - f.x), min(f.y, 1.0 - f.y));
	float grid = smoothstep(0.0, gap, edge);
	color *= lerp(1.0, grid, amount * saturate((scale - 2.0) / 2.0) * 0.8);

	// A red, green and blue stripe inside the pixel, once there is room for it.
	float x = f.x * 3.0;
	float3 band = float3(saturate(1.3 - abs(x - 0.5)), saturate(1.3 - abs(x - 1.5)), saturate(1.3 - abs(x - 2.5)));
	color *= lerp(1.0, band * 1.35, amount * Look.z * saturate((scale - 3.0) / 3.0) * 0.35);

	// Black is the backlight showing through, and the glass takes a little light.
	color = lerp(color, color * 0.93 + 0.045, amount);
	return float4(saturate(color), 1.0) * input.Color;
}

technique Tv
{
	pass P0
	{
		PixelShader = compile PS_MODEL TvPS();
	}
}

technique Monitor
{
	pass P0
	{
		PixelShader = compile PS_MODEL MonitorPS();
	}
}

technique Console
{
	pass P0
	{
		PixelShader = compile PS_MODEL ConsolePS();
	}
}

technique Lcd
{
	pass P0
	{
		PixelShader = compile PS_MODEL LcdPS();
	}
}

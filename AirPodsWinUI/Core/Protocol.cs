using System;
using System.Collections.Generic;

namespace AirPodsDesktop.Core;

public sealed class PodState
{
    public double? Battery { get; set; }
    public bool Charging { get; set; }
    public bool InEar { get; set; }
    public bool InCase { get; set; }
}

public sealed class CaseState
{
    public double? Battery { get; set; }
    public bool Charging { get; set; }
    public bool BothInCase { get; set; }
    public bool LidOpened { get; set; }
}

public sealed class AirPodsState
{
    public ushort ModelId { get; set; }
    public string ModelName { get; set; } = "AirPods";
    public int Color { get; set; }
    public PodState Left { get; set; } = new();
    public PodState Right { get; set; } = new();
    public CaseState Case { get; set; } = new();
    public short Rssi { get; set; }
    public string Address { get; set; } = "";
    public DateTime Updated { get; set; } = DateTime.Now;
    public bool FromLeft { get; set; }

    public string BroadcastSideText => FromLeft ? "左耳广播" : "右耳广播";
}

public static class Protocol
{
    public const ushort AppleCompanyId = 0x004C;

    private static readonly Dictionary<ushort, string> Models = new()
    {
        [0x2002] = "AirPods (第 1 代)",
        [0x200F] = "AirPods (第 2 代)",
        [0x2013] = "AirPods (第 3 代)",
        [0x2019] = "AirPods (第 4 代)",
        [0x2024] = "AirPods Pro (第 2 代 USB-C)",
        [0x200E] = "AirPods Pro",
        [0x2014] = "AirPods Pro (第 2 代)",
        [0x2027] = "AirPods Pro (第 3 代)",
        [0x200A] = "AirPods Max",
        [0x201F] = "AirPods Max (USB-C)",
        [0x202D] = "AirPods Max (USB-C)",
        [0x2003] = "Powerbeats 3",
        [0x2005] = "Beats X",
        [0x2006] = "Beats Solo3",
        [0x2012] = "Beats Fit Pro",
    };

    private static readonly HashSet<ushort> SingleBatteryModels = new() { 0x200A, 0x201F, 0x202D, 0x2003 };
    private static readonly HashSet<ushort> NoEarDetectionModels = new() { 0x2003, 0x2005, 0x2006 };

    public static string ModelName(ushort id) => Models.TryGetValue(id, out var n) ? n : "AirPods";

    public static AirPodsState? Parse(byte[] payload)
    {
        if (payload.Length != 27 || payload[0] != 0x07 || payload[1] != 0x19) return null;

        ushort modelId = (ushort)(payload[3] | (payload[4] << 8));
        byte flags = payload[5];
        bool currInEar = (flags & (1 << 1)) != 0;
        bool bothInCase = (flags & (1 << 2)) != 0;
        bool otherInEar = (flags & (1 << 3)) != 0;
        bool fromLeft = (flags & (1 << 5)) != 0;

        byte bat = payload[6];
        int currRaw = bat & 0x0F;
        int otherRaw = (bat >> 4) & 0x0F;

        byte bat2 = payload[7];
        int caseRaw = bat2 & 0x0F;
        bool currCharging = (bat2 & (1 << 4)) != 0;
        bool otherCharging = (bat2 & (1 << 5)) != 0;
        bool caseCharging = (bat2 & (1 << 6)) != 0;

        bool lidClosed = (payload[8] & (1 << 3)) != 0;

        static double? Pct(int v) => v <= 10 ? v * 10 : null;

        var st = new AirPodsState
        {
            ModelId = modelId,
            ModelName = ModelName(modelId),
            Color = payload[9],
            FromLeft = fromLeft,
            Updated = DateTime.Now,
        };

        double? leftBat = Pct(fromLeft ? currRaw : otherRaw);
        double? rightBat = Pct(fromLeft ? otherRaw : currRaw);
        double? caseBat = Pct(caseRaw);
        bool leftCharging = fromLeft ? currCharging : otherCharging;
        bool rightCharging = fromLeft ? otherCharging : currCharging;
        bool leftInEar = !leftCharging && (fromLeft ? currInEar : otherInEar);
        bool rightInEar = !rightCharging && (fromLeft ? otherInEar : currInEar);

        st.Left = new PodState
        {
            Battery = leftBat,
            Charging = leftCharging,
            InEar = leftInEar,
            InCase = bothInCase || (leftCharging && !leftInEar),
        };
        st.Right = new PodState
        {
            Battery = rightBat,
            Charging = rightCharging,
            InEar = rightInEar,
            InCase = bothInCase || (rightCharging && !rightInEar),
        };
        st.Case = new CaseState
        {
            Battery = caseBat,
            Charging = caseCharging,
            BothInCase = bothInCase,
            LidOpened = !lidClosed,
        };

        if (SingleBatteryModels.Contains(modelId))
        {
            var head = fromLeft ? st.Left : st.Right;
            if (head.Battery is null) head = fromLeft ? st.Right : st.Left;
            st.Left = new PodState { Battery = head.Battery, Charging = head.Charging, InEar = head.InEar };
            st.Right = new PodState { Battery = head.Battery, Charging = head.Charging, InEar = head.InEar };
            st.Case.Battery = null;
            st.Case.Charging = false;
        }

        if (NoEarDetectionModels.Contains(modelId))
        {
            st.Left.InEar = false;
            st.Right.InEar = false;
            st.Case.BothInCase = false;
            st.Case.LidOpened = false;
        }

        return st;
    }

    public static int EarCount(AirPodsState st) => (st.Left.InEar ? 1 : 0) + (st.Right.InEar ? 1 : 0);
}
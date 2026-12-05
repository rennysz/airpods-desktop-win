using System;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace AirPodsDesktop.Controls;

/// <summary>
/// WinUI「设置卡片」样式的一行：左边标题+说明，右边开关。
/// </summary>
public sealed class SettingsRow : UserControl
{
    private readonly TextBlock _title = new() { FontSize = 14 };
    private readonly TextBlock _desc = new() { FontSize = 12, Opacity = 0.65, Margin = new Thickness(0, 2, 0, 0) };
    public ToggleSwitch Toggle { get; } = new() { OnContent = "", OffContent = "", MinWidth = 0 };

    public event EventHandler<bool>? Toggled;

    public SettingsRow(string title, string description)
    {
        _title.Text = title;
        _desc.Text = description;
        _desc.TextWrapping = TextWrapping.Wrap;

        var text = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 12, 0) };
        text.Children.Add(_title);
        text.Children.Add(_desc);

        var grid = new Grid { Padding = new Thickness(16, 10, 16, 10) };
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        Grid.SetColumn(text, 0);
        Grid.SetColumn(Toggle, 1);
        Toggle.VerticalAlignment = VerticalAlignment.Center;
        grid.Children.Add(text);
        grid.Children.Add(Toggle);

        Content = grid;
        Toggle.Toggled += (s, e) =>
        {
            // 程序里回填状态时不要再触发“设置已改变”，否则会把刚读到的配置覆盖成默认值
            if (_suppress) return;
            Toggled?.Invoke(this, Toggle.IsOn);
        };
    }

    private bool _suppress;

    public bool IsOn
    {
        get => Toggle.IsOn;
        set
        {
            _suppress = true;
            try { Toggle.IsOn = value; }
            finally { _suppress = false; }
        }
    }
}
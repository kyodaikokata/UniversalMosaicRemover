using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
record BackupItem(string Name,bool Existed,string? OriginalSha256);
record RuntimeBackup(string TargetDirectory,List<BackupItem> Files);
static class RuntimeSetup {
 static readonly string[] names={"d3d11.dll","d3dcompiler_46.dll","d3dcompiler_47.dll","nvapi64.dll","d3dx.ini"};
 public static string Install(string donor,string exe,string[] hashes){var target=Path.GetDirectoryName(Path.GetFullPath(exe))!;if(!File.Exists(exe))throw new Exception("Game executable not found");if(Process.GetProcessesByName(Path.GetFileNameWithoutExtension(exe)).Length>0)throw new Exception("请先保存进度并关闭该游戏，再部署运行时。");donor=Path.GetFullPath(donor);if(string.Equals(donor,target,StringComparison.OrdinalIgnoreCase))throw new Exception("来源目录和目标目录不能相同。");if(!File.Exists(Path.Combine(donor,"d3d11.dll")))throw new Exception("来源目录中找不到 d3d11.dll。");string rules=hashes.Length==0?"; No effect hashes configured. Runtime setup alone does not disable any effect.\r\n":Inspector.Rule(hashes);
 var backup=Path.Combine(target,"EffectToolBackups",DateTime.Now.ToString("yyyyMMdd-HHmmss-fff")+"-"+Guid.NewGuid().ToString("N")[..6]);Directory.CreateDirectory(backup);var items=new List<BackupItem>();var pending=new Dictionary<string,byte[]>();foreach(var name in names){if(name=="d3dx.ini")pending[name]=Encoding.UTF8.GetBytes(Template+rules);else if(File.Exists(Path.Combine(donor,name)))pending[name]=File.ReadAllBytes(Path.Combine(donor,name));}
 foreach(var name in pending.Keys){var dest=Path.Combine(target,name);bool exists=File.Exists(dest);items.Add(new(name,exists,exists?Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(dest))):null));if(exists)File.Copy(dest,Path.Combine(backup,name));}
 var manifest=new RuntimeBackup(target,items);File.WriteAllText(Path.Combine(backup,"manifest.json"),Inspector.Json(manifest));try{foreach(var pair in pending)File.WriteAllBytes(Path.Combine(target,pair.Key),pair.Value);}catch{Restore(Path.Combine(backup,"manifest.json"));throw;}return Path.Combine(backup,"manifest.json");}
 public static void Restore(string manifestPath){var backup=JsonSerializer.Deserialize<RuntimeBackup>(File.ReadAllText(manifestPath))??throw new Exception("Invalid manifest");var target=Path.GetFullPath(backup.TargetDirectory);foreach(var gameExe in Directory.GetFiles(target,"*-Shipping.exe")){if(Process.GetProcessesByName(Path.GetFileNameWithoutExtension(gameExe)).Length>0)throw new Exception("请先关闭目标游戏，再恢复文件。");}var source=Path.GetDirectoryName(Path.GetFullPath(manifestPath))!;if(!source.StartsWith(Path.Combine(target,"EffectToolBackups")+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))throw new Exception("Backup must be in the target's EffectToolBackups folder");foreach(var item in backup.Files){if(!names.Contains(item.Name,StringComparer.Ordinal))throw new Exception("Unexpected filename in backup");if(item.Existed){var file=Path.Combine(source,item.Name);var hash=Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file)));if(hash!=item.OriginalSha256)throw new Exception("Backup integrity check failed");}}foreach(var item in backup.Files){var dest=Path.Combine(target,item.Name);if(item.Existed)File.Copy(Path.Combine(source,item.Name),dest,true);else if(File.Exists(dest))File.Delete(dest);}}
 const string Template="""
; Unreal Effect Tool - DX11 runtime configuration.
; Source DLLs must be provided locally by the user. No game-specific shader is assumed.
[Logging]
calls=0
input=0
debug=0
[System]
load_library_redirect=2
allow_check_interface=1
allow_create_device=1
allow_platform_update=1
check_foreground_window=1
[Device]
get_resolution_from=swap_chain
[Stereo]
automatic_mode=0
[Hunting]
hunting=0
marking_mode=skip
toggle_hunting = no_modifiers NO_VK_DECIMAL VK_NUMPAD0
previous_pixelshader = no_modifiers NO_VK_DECIMAL VK_NUMPAD1
next_pixelshader = no_modifiers NO_VK_DECIMAL VK_NUMPAD2
mark_pixelshader = no_modifiers NO_VK_DECIMAL VK_NUMPAD3
previous_vertexshader = no_modifiers NO_VK_DECIMAL VK_NUMPAD4
next_vertexshader = no_modifiers NO_VK_DECIMAL VK_NUMPAD5
mark_vertexshader = no_modifiers NO_VK_DECIMAL VK_NUMPAD6
done_hunting = NO_MODIFIERS NO_VK_DECIMAL VK_ADD
reload_fixes = no_modifiers VK_F10
reload_config = no_modifiers VK_F10
show_original = no_modifiers VK_F9
export_shaders=0
export_hlsl=0

""";
}


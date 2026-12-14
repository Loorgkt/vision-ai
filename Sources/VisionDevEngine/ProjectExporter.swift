// ProjectExporter.swift — упаковка проекта в ZIP (чистый Swift, метод
// store, CRC32) без сторонних зависимостей — работает на Linux и iOS.

import Foundation

public enum ExportError: Error, Equatable {
    case encodeFailure(String)
}

public enum ProjectExporter {
    public static func exportZip(project: Project) throws -> Data {
        var entries: [(name: String, data: Data, crc: UInt32, dosTime: UInt16, dosDate: UInt16)] = []
        let (dosTime, dosDate) = Self.dosDateTime(from: project.manifest.updatedAt)

        for file in project.files.sorted(by: { $0.path < $1.path }) {
            guard let data = file.content.data(using: .utf8) else {
                throw ExportError.encodeFailure("Не удалось закодировать \(file.path) в UTF-8")
            }
            entries.append((
                name: file.path,
                data: data,
                crc: crc32(data),
                dosTime: dosTime,
                dosDate: dosDate
            ))
        }
        // Манифест включаем в экспорт (без него непонятно, что за проект).
        let manifestEncoder = JSONEncoder()
        manifestEncoder.dateEncodingStrategy = .iso8601
        manifestEncoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        guard let manifestData = try? manifestEncoder.encode(project.manifest) else {
            throw ExportError.encodeFailure("Не удалось закодировать manifest.json")
        }
        entries.append((
            name: "manifest.json",
            data: manifestData,
            crc: crc32(manifestData),
            dosTime: dosTime,
            dosDate: dosDate
        ))

        var output = Data()
        var centralDirectory: [Data] = []
        var offset: UInt32 = 0

        for entry in entries {
            let nameData = Data(entry.name.utf8)
            let localHeader = Self.localHeader(name: nameData, crc: entry.crc, size: UInt32(entry.data.count), time: entry.dosTime, date: entry.dosDate)
            output.append(localHeader)
            output.append(entry.data)

            let central = Self.centralHeader(
                name: nameData,
                crc: entry.crc,
                size: UInt32(entry.data.count),
                time: entry.dosTime,
                date: entry.dosDate,
                offset: offset
            )
            centralDirectory.append(central)
            offset += UInt32(localHeader.count + entry.data.count)
        }

        let centralStart = offset
        var centralSize: UInt32 = 0
        for record in centralDirectory {
            output.append(record)
            centralSize += UInt32(record.count)
        }
        output.append(Self.endOfCentralDirectory(
            count: UInt16(entries.count),
            centralSize: centralSize,
            centralOffset: centralStart
        ))
        return output
    }

    // MARK: - ZIP structures (little-endian)

    private static func localHeader(name: Data, crc: UInt32, size: UInt32, time: UInt16, date: UInt16) -> Data {
        var data = Data()
        data.appendUInt32(0x04034b50) // local file header signature
        data.appendUInt16(20)         // version needed
        data.appendUInt16(0)          // flags
        data.appendUInt16(0)          // method: store
        data.appendUInt16(time)
        data.appendUInt16(date)
        data.appendUInt32(crc)
        data.appendUInt32(size)       // compressed
        data.appendUInt32(size)       // uncompressed
        data.appendUInt16(UInt16(name.count))
        data.appendUInt16(0)          // extra length
        data.append(name)
        return data
    }

    private static func centralHeader(
        name: Data, crc: UInt32, size: UInt32, time: UInt16, date: UInt16, offset: UInt32
    ) -> Data {
        var data = Data()
        data.appendUInt32(0x02014b50) // central directory header
        data.appendUInt16(20)         // version made by
        data.appendUInt16(20)         // version needed
        data.appendUInt16(0)          // flags
        data.appendUInt16(0)          // method
        data.appendUInt16(time)
        data.appendUInt16(date)
        data.appendUInt32(crc)
        data.appendUInt32(size)
        data.appendUInt32(size)
        data.appendUInt16(UInt16(name.count))
        data.appendUInt16(0)          // extra
        data.appendUInt16(0)          // comment
        data.appendUInt16(0)          // disk number
        data.appendUInt16(0)          // internal attrs
        data.appendUInt32(0)          // external attrs
        data.appendUInt32(offset)
        data.append(name)
        return data
    }

    private static func endOfCentralDirectory(count: UInt16, centralSize: UInt32, centralOffset: UInt32) -> Data {
        var data = Data()
        data.appendUInt32(0x06054b50)
        data.appendUInt16(0) // disk
        data.appendUInt16(0) // central dir disk
        data.appendUInt16(count)
        data.appendUInt16(count)
        data.appendUInt32(centralSize)
        data.appendUInt32(centralOffset)
        data.appendUInt16(0) // comment length
        return data
    }

    static func dosDateTime(from date: Date) -> (UInt16, UInt16) {
        let calendar = Calendar(identifier: .gregorian)
        var utc = Calendar(identifier: .gregorian)
        utc.timeZone = TimeZone(identifier: "UTC") ?? .current
        let comps = utc.dateComponents(
            [.year, .month, .day, .hour, .minute, .second], from: date
        )
        let year = max(1980, comps.year ?? 1980)
        let month = comps.month ?? 1
        let day = comps.day ?? 1
        let hour = comps.hour ?? 0
        let minute = comps.minute ?? 0
        let second = comps.second ?? 0
        _ = calendar
        let dosDate = UInt16(((year - 1980) << 9) | (month << 5) | day)
        let dosTime = UInt16((hour << 11) | (minute << 5) | (second / 2))
        return (dosTime, dosDate)
    }
}

// MARK: - CRC32

private let crc32Table: [UInt32] = {
    (0..<256).map { index -> UInt32 in
        var value = UInt32(index)
        for _ in 0..<8 {
            if value & 1 == 1 {
                value = 0xEDB88320 ^ (value >> 1)
            } else {
                value >>= 1
            }
        }
        return value
    }
}()

func crc32(_ data: Data) -> UInt32 {
    var crc: UInt32 = 0xFFFFFFFF
    for byte in data {
        let tableIndex = Int((crc ^ UInt32(byte)) & 0xFF)
        crc = crc32Table[tableIndex] ^ (crc >> 8)
    }
    return crc ^ 0xFFFFFFFF
}

private extension Data {
    mutating func appendUInt16(_ value: UInt16) {
        append(UInt8(value & 0xFF))
        append(UInt8((value >> 8) & 0xFF))
    }

    mutating func appendUInt32(_ value: UInt32) {
        append(UInt8(value & 0xFF))
        append(UInt8((value >> 8) & 0xFF))
        append(UInt8((value >> 16) & 0xFF))
        append(UInt8((value >> 24) & 0xFF))
    }
}

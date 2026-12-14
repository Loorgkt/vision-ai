// ZipArchive.swift — публичный сборщик ZIP (метод store, CRC32) на чистом
// Swift. Используется ProjectExporter и креаторами Этапа 4.

import Foundation

public enum ZipArchive {
    public struct Entry: Sendable {
        public var path: String
        public var data: Data

        public init(path: String, data: Data) {
            self.path = path
            self.data = data
        }
    }

    public static func entries(
        files: [(path: String, data: Data)],
        extraEntries: [(path: String, data: Data)] = [],
        date: Date = Date()
    ) throws -> Data {
        let (dosTime, dosDate) = ProjectExporter.dosDateTime(from: date)
        var all: [(name: String, data: Data, crc: UInt32)] = []
        for f in files {
            all.append((f.path, f.data, crc32(f.data)))
        }
        for e in extraEntries {
            all.append((e.path, e.data, crc32(e.data)))
        }

        var output = Data()
        var centralDirectory: [Data] = []
        var offset: UInt32 = 0

        for entry in all {
            let nameData = Data(entry.name.utf8)
            let localHeader = localHeader(
                name: nameData, crc: entry.crc,
                size: UInt32(entry.data.count), time: dosTime, date: dosDate
            )
            output.append(localHeader)
            output.append(entry.data)
            let central = centralHeader(
                name: nameData, crc: entry.crc,
                size: UInt32(entry.data.count), time: dosTime, date: dosDate,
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
        output.append(endOfCentralDirectory(
            count: UInt16(all.count), centralSize: centralSize, centralOffset: centralStart
        ))
        return output
    }

    private static func localHeader(name: Data, crc: UInt32, size: UInt32, time: UInt16, date: UInt16) -> Data {
        var data = Data()
        data.appendUInt32(0x04034b50)
        data.appendUInt16(20)
        data.appendUInt16(0)
        data.appendUInt16(0)
        data.appendUInt16(time)
        data.appendUInt16(date)
        data.appendUInt32(crc)
        data.appendUInt32(size)
        data.appendUInt32(size)
        data.appendUInt16(UInt16(name.count))
        data.appendUInt16(0)
        data.append(name)
        return data
    }

    private static func centralHeader(
        name: Data, crc: UInt32, size: UInt32, time: UInt16, date: UInt16, offset: UInt32
    ) -> Data {
        var data = Data()
        data.appendUInt32(0x02014b50)
        data.appendUInt16(20)
        data.appendUInt16(20)
        data.appendUInt16(0)
        data.appendUInt16(0)
        data.appendUInt16(time)
        data.appendUInt16(date)
        data.appendUInt32(crc)
        data.appendUInt32(size)
        data.appendUInt32(size)
        data.appendUInt16(UInt16(name.count))
        data.appendUInt16(0)
        data.appendUInt16(0)
        data.appendUInt16(0)
        data.appendUInt16(0)
        data.appendUInt32(0)
        data.appendUInt32(offset)
        data.append(name)
        return data
    }

    private static func endOfCentralDirectory(count: UInt16, centralSize: UInt32, centralOffset: UInt32) -> Data {
        var data = Data()
        data.appendUInt32(0x06054b50)
        data.appendUInt16(0)
        data.appendUInt16(0)
        data.appendUInt16(count)
        data.appendUInt16(count)
        data.appendUInt32(centralSize)
        data.appendUInt32(centralOffset)
        data.appendUInt16(0)
        return data
    }
}

extension ProjectExporter {
    static func dosDateTime(from date: Date) -> (UInt16, UInt16) {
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
        let dosDate = UInt16(((year - 1980) << 9) | (month << 5) | day)
        let dosTime = UInt16((hour << 11) | (minute << 5) | (second / 2))
        return (dosTime, dosDate)
    }
}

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

extension Data {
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

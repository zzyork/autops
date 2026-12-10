export interface HostBasicInfoAddress {
  interface: string
  address: string
}

export interface HostBasicInfo {
  host_id: number
  version: number
  access_snapshot: string
  name: string
  addresses: HostBasicInfoAddress[]
}

export interface HostBasicInfoUpdate {
  version: number
  access_snapshot: string
  name: string
  lan_ip: string
}
